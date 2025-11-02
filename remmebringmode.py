import os
import json
from flask import Flask, request, jsonify
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters
)
import google.generativeai as genai
import asyncio
import threading
from datetime import datetime

# === تنظیمات ===
genai.configure(api_key="AIzaSyAlJYb7uXVp5ZL7JhLxZEKxIUAq7nU67oo")
TOKEN = "8239510008:AAHyX9g6gyJIPubWB9cZrl2vux5187hW59o"

with open('prompt.txt', encoding='utf-8') as f:
    prompt_text = f.read()

model = genai.GenerativeModel('gemini-2.0-flash')
app = Flask(__name__)

# === ذخیره سازی تاریخچه مکالمات ===
class ChatMemory:
    def __init__(self):
        self.user_histories = {}
        self.max_history = 10  # آخرین 10 مکالمه را نگه دار
    
    def add_message(self, user_id, role, message):
        if user_id not in self.user_histories:
            self.user_histories[user_id] = []
        
        self.user_histories[user_id].append({
            "role": role,
            "message": message,
            "timestamp": datetime.now().isoformat()
        })
        
        # فقط آخرین max_history مکالمه را نگه دار
        if len(self.user_histories[user_id]) > self.max_history:
            self.user_histories[user_id] = self.user_histories[user_id][-self.max_history:]
    
    def get_history(self, user_id):
        return self.user_histories.get(user_id, [])
    
    def get_formatted_history(self, user_id):
        """تاریخچه را برای ارسال به Gemini فرمت می‌کند"""
        history = self.get_history(user_id)
        formatted = []
        for msg in history:
            formatted.append({
                "role": "user" if msg["role"] == "user" else "model",
                "parts": msg["message"]
            })
        return formatted
    
    def clear_history(self, user_id):
        if user_id in self.user_histories:
            del self.user_histories[user_id]

chat_memory = ChatMemory()

# === ساخت اپلیکیشن تلگرام ===
application = Application.builder().token(TOKEN).build()

# === Event Loop ===
loop = asyncio.new_event_loop()
def run_loop():
    asyncio.set_event_loop(loop)
    loop.run_forever()

threading.Thread(target=run_loop, daemon=True).start()

# === دستورات ===
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    welcome_msg = """سلام 👋 من ربات هوش مصنوعی نانونت هستم 🌟

دستورات موجود:
/start - راهنمایی
/clear - پاک کردن حافظه مکالمات
/history - مشاهده تاریخچه مکالمات"""
    
    await update.message.reply_text(welcome_msg)

async def clear_memory(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    chat_memory.clear_history(user_id)
    await update.message.reply_text("✅ حافظه مکالمات شما پاک شد.")

async def show_history(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    history = chat_memory.get_history(user_id)
    
    if not history:
        await update.message.reply_text("📝 هیچ مکالمه‌ای در تاریخچه وجود ندارد.")
        return
    
    history_text = "📖 تاریخچه مکالمات شما:\n\n"
    for i, msg in enumerate(history[-5:], 1):  # آخرین ۵ مکالمه
        role_emoji = "👤" if msg["role"] == "user" else "🤖"
        history_text += f"{role_emoji} {msg['message'][:100]}...\n\n"
    
    await update.message.reply_text(history_text)

# === پاسخ به پیام‌های عادی ===
async def chat_response(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_message = update.message.text
    user_id = update.effective_user.id
    
    # ذخیره پیام کاربر
    chat_memory.add_message(user_id, "user", user_message)
    
    try:
        # ساخت تاریخچه برای Gemini
        full_history = [{'role': 'user', 'parts': prompt_text}]
        full_history.extend(chat_memory.get_formatted_history(user_id))
        
        # ایجاد چت با تاریخچه
        chat = model.start_chat(history=full_history)
        response = chat.send_message(user_message)
        ai_reply = response.text
        
        # ذخیره پاسخ ربات
        chat_memory.add_message(user_id, "assistant", ai_reply)
        
        await update.message.reply_text(ai_reply)
        
    except Exception as e:
        print(f"Error: {e}")
        await update.message.reply_text("⚠️ خطایی رخ داد، لطفاً دوباره تلاش کنید.")

# === اضافه کردن هندلرها ===
application.add_handler(CommandHandler("start", start))
application.add_handler(CommandHandler("clear", clear_memory))
application.add_handler(CommandHandler("history", show_history))
application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, chat_response))

# === API برای دریافت تاریخچه مکالمات ===
@app.route('/api/chat_history/<user_id>')
def get_chat_history(user_id):
    """دریافت تاریخچه مکالمات کاربر بر اساس آیدی"""
    try:
        history = chat_memory.get_history(int(user_id))
        return jsonify({
            "user_id": user_id,
            "history": history,
            "count": len(history)
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 400

@app.route('/api/all_users')
def get_all_users():
    """دریافت لیست تمام کاربرانی که با ربات صحبت کرده‌اند"""
    users = []
    for user_id, history in chat_memory.user_histories.items():
        users.append({
            "user_id": user_id,
            "message_count": len(history),
            "last_active": history[-1]["timestamp"] if history else None
        })
    return jsonify({"users": users})

# === وب‌هوک و مدیریت ===
@app.route(f'/{TOKEN}', methods=['POST'])
def webhook():
    try:
        json_data = request.get_json(force=True)
        update = Update.de_json(json_data, application.bot)
        
        future = asyncio.run_coroutine_threadsafe(
            application.process_update(update), 
            loop
        )
        future.result(timeout=10)
        
        return 'ok', 200
    except Exception as e:
        print(f"Webhook error: {e}")
        return 'error', 500

@app.route('/set_webhook')
def set_webhook():
    try:
        webhook_url = f"https://hidden-cam.onrender.com/{TOKEN}"
        future = asyncio.run_coroutine_threadsafe(
            application.bot.set_webhook(webhook_url),
            loop
        )
        result = future.result(timeout=10)
        return f"Webhook set successfully: {result}"
    except Exception as e:
        return f"Error: {e}"

@app.route('/')
def index():
    return '<h1 style="color:blue;">ربات فعال شد 🤖</h1>', 200

# === راه‌اندازی ===
async def init_application():
    await application.initialize()
    await application.start()

asyncio.run_coroutine_threadsafe(init_application(), loop)

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 10000))
    app.run(host='0.0.0.0', port=port)