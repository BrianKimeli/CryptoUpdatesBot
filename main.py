import asyncio
import logging
import difflib  # Added for similarity checking
from telegram import Bot, Update
from telegram.ext import Application, CommandHandler, ContextTypes, JobQueue

# --- Configuration ---
# You MUST replace these with your actual values.
# 1. Get your BOT_TOKEN from @BotFather on Telegram.
BOT_TOKEN = "8523507598:AAEp8Gd8EXtr8u-9YZpFYfQNQbl29mCqowY" 
# 2. Get your CHAT_ID. This is the username (@yourchannelname) or the ID 
# (e.g., -100123456789) of your channel. The bot MUST be an admin in this channel.
CHANNEL_CHAT_ID = "@uptodatecrypto" 
# The search query for the scheduled content fetching
SEARCH_QUERY = "latest cryptocurrency news"

# --- Memory for Duplicate Checking ---
# Stores the last 10 posts to compare against new content
POST_HISTORY = []

def is_content_too_similar(new_text, history_list, threshold=0.8):
    """
    Checks if new_text is more than 80% similar to anything in history_list.
    Returns True if it is a duplicate/similar.
    """
    for old_text in history_list:
        # Calculate similarity ratio (0.0 to 1.0)
        similarity = difflib.SequenceMatcher(None, new_text, old_text).ratio()
        if similarity > threshold:
            return True
    return False

# --- Gemini API Setup ---
# This function simulates fetching content online using the Gemini API.
# In a real-world scenario, you would install 'google-genai' and use it.
# For this example, we simulate the API call using a standard Python structure.
# NOTE: The provided environment variable __api_key will be used in the fetch call.
# You MUST run this code in an environment where network requests are allowed (like Canvas).
async def fetch_online_content(query: str) -> str:
    """Simulates fetching real-time content using the Gemini API."""
    
    # ----------------------------------------------------------------------------------
    # IMPORTANT: The API key for the Gemini model is automatically provided by the 
    # Canvas environment via the 'apiKey' variable (set to "" in the example).
    # You do NOT need to set the API key if running this code within the Canvas environment.
    # ----------------------------------------------------------------------------------
    
    # 1. Configuration for the Gemini API call
    system_prompt = "You are a concise news aggregation bot. Summarize the key finding from the search results in a short paragraph suitable for a Telegram channel post. Include relevant source links."
    user_query = f"Find and summarize the: {query}"
    apiKey = "AIzaSyDGU4op4frKytA0tdY0phJ7SmHhWLcFlII" 
    apiUrl = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-preview-09-2025:generateContent?key={apiKey}"

    payload = {
        "contents": [{"parts": [{"text": user_query}]}],
        "tools": [{"google_search": {}}],  # Use Google Search for grounding
        "systemInstruction": {"parts": [{"text": system_prompt}]},
    }

    # 2. Function to handle API call with exponential backoff
    async def make_api_call(url, data, retries=5):
        import httpx # httpx is an excellent async HTTP library, assumed available in many Python environments
        for i in range(retries):
            try:
                # We use httpx.AsyncClient for asynchronous requests
                async with httpx.AsyncClient() as client:
                    response = await client.post(
                        url, 
                        json=data, 
                        headers={'Content-Type': 'application/json'},
                        timeout=30.0 # Set a reasonable timeout
                    )
                    response.raise_for_status()
                    return response.json()
            except httpx.HTTPStatusError as e:
                logging.error(f"HTTP error on attempt {i+1}: {e.response.status_code}. Retrying...")
                await asyncio.sleep(2 ** i) # Exponential backoff
            except Exception as e:
                logging.error(f"Request failed on attempt {i+1}: {e}. Retrying...")
                await asyncio.sleep(2 ** i) # Exponential backoff
        raise Exception("Gemini API request failed after multiple retries.")

    # 3. Call the API
    try:
        result = await make_api_call(apiUrl, payload)
    except Exception as e:
        return f"🚨 Error fetching content: {e}"

    # 4. Process and format the response
    candidate = result.get('candidates', [{}])[0]
    generated_text = candidate.get('content', {}).get('parts', [{}])[0].get('text', "No summary generated.")
    
    # Extract grounding sources for citations
    sources = []
    grounding_metadata = candidate.get('groundingMetadata', {})
    if grounding_metadata and grounding_metadata.get('groundingAttributions'):
        sources = [
            f"[{i+1}] {a.get('web', {}).get('title')} ({a.get('web', {}).get('uri', '#')})"
            for i, a in enumerate(grounding_metadata['groundingAttributions'])
            if a.get('web') and a.get('web').get('uri') and a.get('web').get('title')
        ]
        
    source_text = "\n\nSources:\n" + "\n".join(sources) if sources else ""
    
    # Final Channel Post Format
    post_title = f"✨ Crypto Updates: ✨"
    
    return f"{post_title}\n\n{generated_text}{source_text}"


# --- Telegram Handlers ---

async def start_command(update, context):
    """Greets the user and explains the bot's capabilities."""
    welcome_message = (
        "Hello! I am your Telegram Channel Automation Agent. 🤖\n\n"
        "My purpose is to automatically fetch content online and post it to your channel.\n\n"
        "Commands:\n"
        "/postnow - Immediately fetches the latest content and posts it to the channel.\n"
        "/status - Check the status of the scheduled job.\n\n"
        "Note: I am currently set to post automatically every 6 hours."
    )
    await update.message.reply_text(welcome_message)

async def post_now_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler for the /postnow command. Triggers content fetching and posting."""
    await update.message.reply_text("Fetching and posting content immediately...")
    await post_scheduled_content(context)
    await update.message.reply_text("Post attempt complete.")

async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler for the /status command. Provides information about the scheduled job."""
    
    # Check if the job is scheduled
    current_jobs = context.job_queue.get_jobs_by_name('scheduled_content_post')
    
    if not current_jobs:
        status_text = "The automatic content posting job is currently not scheduled or running."
    else:
        job = current_jobs[0]
        status_text = (
            "✅ Automatic content posting is active.\n"
            f"Query: '{SEARCH_QUERY}'\n"
            f"Interval: Every {job.interval} seconds ({(job.interval / 3600):.1f} hours)\n"
            f"Next run: {job.next_run_time.strftime('%Y-%m-%d %H:%M:%S')} UTC\n"
            f"History size: {len(POST_HISTORY)} items"
        )
    await update.message.reply_text(status_text)


async def post_scheduled_content(context: ContextTypes.DEFAULT_TYPE):
    """The scheduled job function that fetches content and posts it to the channel."""
    
    logging.info("Scheduled job: Starting content fetching...")
    
    # 1. Fetch content using the simulated Gemini API call
    content_to_post = await fetch_online_content(SEARCH_QUERY)
    
    # --- DUPLICATE CHECK START ---
    # Check if this content is too similar to what we recently posted
    if is_content_too_similar(content_to_post, POST_HISTORY):
        logging.info("🚫 SKIPPED: Content is too similar to a recent post.")
        # Optionally notify the admin log (not the channel)
        # await context.bot.send_message(chat_id=context.job.chat_id, text="Skipped duplicate content.")
        return
    # --- DUPLICATE CHECK END ---

    # 2. Post the content to the channel
    try:
        bot: Bot = context.bot
        await bot.send_message(
            chat_id=CHANNEL_CHAT_ID,
            text=content_to_post,
            parse_mode='Markdown',
            disable_web_page_preview=False # Allows link previews to show
        )
        logging.info(f"Successfully posted content to channel: {CHANNEL_CHAT_ID}")
        
        # --- HISTORY UPDATE ---
        POST_HISTORY.append(content_to_post)
        # Keep only the last 10 items to save memory
        if len(POST_HISTORY) > 10:
            POST_HISTORY.pop(0)
            
    except Exception as e:
        logging.error(f"Error posting to Telegram channel: {e}")
        # Optionally, notify the bot admin (the user who started the bot)
        await context.bot.send_message(
            chat_id=context.job.user_id or context.job.chat_id,
            text=f"🔴 FAILED to post content to channel `{CHANNEL_CHAT_ID}`: {e}"
        )


# --- Main Application Setup ---

def main():
    """Starts the bot."""
    
    # Enable logging
    logging.basicConfig(
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        level=logging.INFO
    )
    
    # 1. Create the Application and pass it your bot's token.
    application = Application.builder().token(BOT_TOKEN).build()
    
    # 2. Setup the Job Queue
    job_queue: JobQueue = application.job_queue
    
    # Set the posting interval (e.g., 6 hours = 6 * 3600 seconds)
    POSTING_INTERVAL_SECONDS = 0.5 * 3600
    
    # Schedule the job to run repeatedly
    job_queue.run_repeating(
        post_scheduled_content, 
        interval=POSTING_INTERVAL_SECONDS, 
        first=60, # Run the first one 60 seconds after startup
        name='scheduled_content_post'
    )

    # 3. Add Handlers for commands
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("postnow", post_now_command))
    application.add_handler(CommandHandler("status", status_command))

    # 4. Start the Bot
    logging.info("Bot is starting... Press Ctrl+C to stop.")
    application.run_polling()

if __name__ == '__main__':
    main()

# EOF Marker is for the Canvas environment and should be the last line