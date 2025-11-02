import os
import json
import time
from flask import Flask, request, jsonify
from telegram import Update, BotCommand, ReplyKeyboardMarkup, ReplyKeyboardRemove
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
import requests

# === تنظیمات ===
genai.configure(api_key="AIzaSyAlJYb7uXVp5ZL7JhLxZEKxIUAq7nU67oo")
TOKEN = "8239510008:AAHyX9g6gyJIPubWB9cZrl2vux5187hW59o"

with open('prompt.txt', encoding='utf-8') as f:
    prompt_text = f.read()

model = genai.GenerativeModel('gemini-2.0-flash')
app = Flask(__name__)

# === تنظیمات Supabase ===
SUPABASE_URL = "https://bzggdqweubdeconwaaok.supabase.co"
SUPABASE_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImJ6Z2dkcXdldWJkZWNvbndhYW9rIiwicm9sZSI6ImFub24iLCJpYXQiOjE3NjAwMTgzMzEsImV4cCI6MjA3NTU5NDMzMX0.nwV7nwTRvM1ctleGuQTsESBzk6GS4Un388W5ZP01EvU"

HEADERS = {
    "apikey": SUPABASE_KEY,
    "Authorization": f"Bearer {SUPABASE_KEY}",
    "Content-Type": "application/json",
    "Prefer": "return=representation"
}

print("🔧 Initializing Supabase connection...")

# === مدیریت اسپم ===
class SpamProtection:
    def __init__(self):
        self.user_last_message = {}  # {user_id: timestamp}
        self.user_pending_response = {}  # {user_id: bool}
        self.user_warning_sent = {}  # {user_id: bool}
        self.cooldown_period = 3  # ثانیه
    
    def can_send_message(self, user_id):
        """بررسی آیا کاربر می‌تواند پیام بفرستد"""
        current_time = time.time()
        
        # اگر کاربر در حال انتظار برای پاسخ است
        if self.user_pending_response.get(user_id, False):
            last_message_time = self.user_last_message.get(user_id, 0)
            if current_time - last_message_time < self.cooldown_period:
                return False
        
        # به‌روزرسانی زمان آخرین پیام
        self.user_last_message[user_id] = current_time
        self.user_pending_response[user_id] = True
        self.user_warning_sent[user_id] = False
        return True
    
    def mark_response_sent(self, user_id):
        """علامت گذاری اینکه پاسخ ارسال شد"""
        self.user_pending_response[user_id] = False
    
    def send_warning(self, user_id):
        """ارسال هشدار به کاربر"""
        if not self.user_warning_sent.get(user_id, False):
            self.user_warning_sent[user_id] = True
            return True
        return False

spam_protection = SpamProtection()

# === مدیریت کاربران با REST API ===
def get_user(user_id):
    """دریافت کاربر از دیتابیس"""
    try:
        response = requests.get(
            f"{SUPABASE_URL}/rest/v1/users?user_id=eq.{user_id}",
            headers=HEADERS
        )
        
        if response.status_code == 200:
            data = response.json()
            return data[0] if data else None
        else:
            print(f"❌ Error getting user: {response.status_code} - {response.text}")
            return None
    except Exception as e:
        print(f"❌ Exception getting user: {e}")
        return None

def add_user(user_data):
    """افزودن کاربر جدید"""
    try:
        response = requests.post(
            f"{SUPABASE_URL}/rest/v1/users",
            headers=HEADERS,
            json=user_data
        )
        
        if response.status_code in [200, 201]:
            result = response.json()
            return result[0] if isinstance(result, list) and result else user_data
        else:
            print(f"❌ Error adding user: {response.status_code} - {response.text}")
            return None
    except Exception as e:
        print(f"❌ Exception adding user: {e}")
        return None

def update_user_name(user_id, first_name, last_name=""):
    """به‌روزرسانی نام کاربر"""
    try:
        response = requests.patch(
            f"{SUPABASE_URL}/rest/v1/users?user_id=eq.{user_id}",
            headers=HEADERS,
            json={
                "first_name": first_name,
                "last_name": last_name
            }
        )
        
        if response.status_code == 200:
            result = response.json()
            return result[0] if result else None
        else:
            print(f"❌ Error updating user: {response.status_code} - {response.text}")
            return None
    except Exception as e:
        print(f"❌ Exception updating user: {e}")
        return None

def get_all_users():
    """دریافت تمام کاربران"""
    try:
        response = requests.get(
            f"{SUPABASE_URL}/rest/v1/users?select=*",
            headers=HEADERS
        )
        
        if response.status_code == 200:
            users = response.json()
            return users
        else:
            print(f"❌ Error getting users: {response.status_code} - {response.text}")
            return []
    except Exception as e:
        print(f"❌ Exception getting users: {e}")
        return []

# === مدیریت کلاس‌های آینده - نسخه اصلاح شده ===
def get_upcoming_classes():
    """دریافت کلاس‌های آینده از دیتابیس"""
    try:
        response = requests.get(
            f"{SUPABASE_URL}/rest/v1/upcoming_classes?select=*",
            headers=HEADERS
        )
        
        if response.status_code == 200:
            classes = response.json()
            print(f"✅ Retrieved {len(classes)} classes from database")
            return classes
        else:
            print(f"❌ Error getting classes: {response.status_code} - {response.text}")
            return []
    except Exception as e:
        print(f"❌ Exception getting classes: {e}")
        return []

def get_classes_by_category(category, gender=None, class_type=None, subclass=None):
    """دریافت کلاس‌ها بر اساس دسته‌بندی"""
    try:
        # ساخت URL با فیلترهای دینامیک
        filters = [f"category=eq.{category}"]
        
        if gender:
            filters.append(f"gender=eq.{gender}")
        if class_type:
            filters.append(f"class_type=eq.{class_type}")
        if subclass:
            filters.append(f"subclass=eq.{subclass}")
            
        url = f"{SUPABASE_URL}/rest/v1/upcoming_classes?{'&'.join(filters)}"
        
        response = requests.get(url, headers=HEADERS)
        
        if response.status_code == 200:
            classes = response.json()
            return classes
        else:
            print(f"❌ Error getting classes by category: {response.status_code} - {response.text}")
            return []
    except Exception as e:
        print(f"❌ Exception getting classes by category: {e}")
        return []

def add_upcoming_class(class_data):
    """افزودن کلاس جدید - نسخه کاملاً اصلاح شده"""
    try:
        print(f"🔧 Attempting to add class with data: {class_data}")
        
        # حذف فیلدهای اضافی که ممکن است باعث ارور شوند
        clean_data = {k: v for k, v in class_data.items() if v is not None and v != ''}
        
        response = requests.post(
            f"{SUPABASE_URL}/rest/v1/upcoming_classes",
            headers=HEADERS,
            json=clean_data
        )
        
        print(f"📡 Response status: {response.status_code}")
        print(f"📡 Response text: {response.text}")
        
        if response.status_code in [200, 201, 204]:
            if response.text:
                result = response.json()
                print(f"✅ Class added successfully: {result}")
                return result[0] if isinstance(result, list) and result else clean_data
            else:
                print("✅ Class added successfully (empty response)")
                return clean_data
        else:
            print(f"❌ Error adding class: {response.status_code} - {response.text}")
            return None
    except Exception as e:
        print(f"❌ Exception adding class: {e}")
        return None

def delete_upcoming_class(class_id):
    """حذف کلاس"""
    try:
        response = requests.delete(
            f"{SUPABASE_URL}/rest/v1/upcoming_classes?id=eq.{class_id}",
            headers=HEADERS
        )
        
        if response.status_code == 200:
            return True
        else:
            print(f"❌ Error deleting class: {response.status_code} - {response.text}")
            return False
    except Exception as e:
        print(f"❌ Exception deleting class: {e}")
        return False

# === تست اتصال Supabase ===
def test_supabase_connection():
    """تست اتصال به Supabase"""
    try:
        response = requests.get(
            f"{SUPABASE_URL}/rest/v1/users?limit=1",
            headers=HEADERS
        )
        if response.status_code == 200:
            print("✅ Supabase connection successful!")
            return True
        else:
            print(f"❌ Supabase connection failed: {response.status_code}")
            return False
    except Exception as e:
        print(f"❌ Supabase connection error: {e}")
        return False

# تست اتصال در شروع برنامه
test_supabase_connection()

# === لیست استادان ===
TEACHERS = {
    "english": [
        {
            "name": "عنایت الله امانزی",
            "english_name": "Enayatollah Amanzay", 
            "telegram_id": "Enayat1397"
        },
        {
            "name":"فریدون عظیمی",
            "english_name": "Faraidoon Azimi",
            "telegram_id": "FaraidoonAzimi"
        },
        {
            "name":"حارث سارومی",
            "english_name": "Hares Saromi",
            "telegram_id": "Haris0_0"
        }
    ],
    "computer": [
        {
            "name": "احمد ولی شریفی",
            "english_name": "Ahmad Wali Sharifi",
            "telegram_id": "AhmadwaliSh"
        },
         {
            "name": "محمد طیب رحمانی",
            "english_name": "Mohammad Tabib Rahmani",
            "telegram_id": "tayyeb_rahmani"
        },
         {
            "name": "امید حبیبی",
            "english_name": "Omid Habibi",
            "telegram_id": "Habibi3230"
        }
    ]
}

# === ساختار داده‌ای برای کلاس‌های آینده ===
UPCOMING_CLASSES = {
    "english": {
        "female": {
            "online": ["کلاس آنلاین انگلیسی سطح 1", "کلاس آنلاین انگلیسی سطح 2"],
            "speaknow": ["SpeakNow 1", "SpeakNow 2", "SpeakNow 3", "SpeakNow 4"],
            "pre_toefl": ["پری تافل مقدماتی", "پری تافل پیشرفته"],
            "start": ["استارت انگلیسی", "استارت مکالمه"]
        },
        "male": {
            "online": ["کلاس آنلاین انگلیسی سطح 1", "کلاس آنلاین انگلیسی سطح 2"],
            "speaknow": ["SpeakNow 1", "SpeakNow 2", "SpeakNow 3", "SpeakNow 4"],
            "pre_toefl": ["پری تافل مقدماتی", "پری تافل پیشرفته"],
            "start": ["استارت انگلیسی", "استارت مکالمه"]
        }
    },
    "computer": {
        "female": {
            "programming": {
                "python": ["پایتون مقدماتی", "پایتون پیشرفته", "پایتون برای داده‌کاوی"],
                "java": ["جاوا مقدماتی", "جاوا پیشرفته", "جاوا برای اندروید"],
                "javascript": ["جاوااسکریپت مقدماتی", "جاوااسکریپت پیشرفته", "Node.js"],
                "cplusplus": ["سی پلاس پلاس مقدماتی", "سی پلاس پلاس پیشرفته"]
            },
            "web_development": {
                "html_css": ["HTML و CSS مقدماتی", "HTML و CSS پیشرفته"],
                "javascript": ["جاوااسکریپت برای وب", "jQuery"],
                "fullstack": ["فول استک MERN", "فول استک MEAN"],
                "react": ["ری‌اکت مقدماتی", "ری‌اکت پیشرفته", "React Native"]
            },
            "graphics": ["فتوشاپ مقدماتی", "فتوشاپ پیشرفته", "طراحی گرافیک"],
            "accounting": ["حسابداری کویک بوکس"],
            "general": {
                "icdl": ["ICDL مقدماتی", "ICDL پیشرفته"],
                "it": ["IT Essentials", "شبکه‌های کامپیوتری"],
                "other": ["کلاس‌های متفرقه کامپیوتر"]
            }
        },
        "male": {
            "programming": {
                "python": ["پایتون مقدماتی", "پایتون پیشرفته", "پایتون برای داده‌کاوی"],
                "java": ["جاوا مقدماتی", "جاوا پیشرفته", "جاوا برای اندروید"],
                "javascript": ["جاوااسکریپت مقدماتی", "جاوااسکریپت پیشرفته", "Node.js"],
                "cplusplus": ["سی پلاس پلاس مقدماتی", "سی پلاس پلاس پیشرفته"]
            },
            "web_development": {
                "html_css": ["HTML و CSS مقدماتی", "HTML و CSS پیشرفته"],
                "javascript": ["جاوااسکریپت برای وب", "jQuery"],
                "fullstack": ["فول استک MERN", "فول استک MEAN"],
                "react": ["ری‌اکت مقدماتی", "ری‌اکت پیشرفته", "React Native"]
            },
            "graphics": ["فتوشاپ مقدماتی", "فتوشاپ پیشرفته", "طراحی گرافیک"],
            "accounting": ["حسابداری کویک بوکس"],
            "general": {
                "icdl": ["ICDL مقدماتی", "ICDL پیشرفته"],
                "it": ["IT Essentials", "شبکه‌های کامپیوتری"],
                "other": ["کلاس‌های متفرقه کامپیوتر"]
            }
        }
    }
}

# === ذخیره سازی تاریخچه مکالمات ===
class ChatMemory:
    def __init__(self):
        self.user_histories = {}
        self.max_history = 40
        self.user_names = {}  # کش برای نام کاربران
        self.user_registration_states = {}  # وضعیت ثبت نام کاربران
        self.user_menu_states = {}  # وضعیت منوی کاربران
        self.user_translation_states = {}  # وضعیت ترجمه کاربران
        self.user_upcoming_classes_states = {}  # وضعیت منوی کلاس‌های آینده
    
    def add_message(self, user_id, role, message):
        if user_id not in self.user_histories:
            self.user_histories[user_id] = []
        
        self.user_histories[user_id].append({
            "role": role,
            "message": message,
            "timestamp": datetime.now().isoformat()
        })
        
        if len(self.user_histories[user_id]) > self.max_history:
            self.user_histories[user_id] = self.user_histories[user_id][-self.max_history:]
    
    def get_history(self, user_id):
        return self.user_histories.get(user_id, [])
    
    def get_formatted_history(self, user_id):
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
    
    def set_user_name(self, user_id, name):
        self.user_names[user_id] = name
    
    def get_user_name(self, user_id):
        return self.user_names.get(user_id)
    
    def set_registration_state(self, user_id, state):
        self.user_registration_states[user_id] = state
    
    def get_registration_state(self, user_id):
        return self.user_registration_states.get(user_id)
    
    def clear_registration_state(self, user_id):
        if user_id in self.user_registration_states:
            del self.user_registration_states[user_id]
    
    def set_menu_state(self, user_id, state):
        self.user_menu_states[user_id] = state
    
    def get_menu_state(self, user_id):
        return self.user_menu_states.get(user_id)
    
    def clear_menu_state(self, user_id):
        if user_id in self.user_menu_states:
            del self.user_menu_states[user_id]
    
    def set_translation_state(self, user_id, state):
        self.user_translation_states[user_id] = state
    
    def get_translation_state(self, user_id):
        return self.user_translation_states.get(user_id)
    
    def clear_translation_state(self, user_id):
        if user_id in self.user_translation_states:
            del self.user_translation_states[user_id]
    
    def set_upcoming_classes_state(self, user_id, state):
        self.user_upcoming_classes_states[user_id] = state
    
    def get_upcoming_classes_state(self, user_id):
        return self.user_upcoming_classes_states.get(user_id)
    
    def clear_upcoming_classes_state(self, user_id):
        if user_id in self.user_upcoming_classes_states:
            del self.user_upcoming_classes_states[user_id]

chat_memory = ChatMemory()

# === ساخت اپلیکیشن تلگرام ===
application = Application.builder().token(TOKEN).build()

# === Event Loop ===
loop = asyncio.new_event_loop()
def run_loop():
    asyncio.set_event_loop(loop)
    loop.run_forever()

threading.Thread(target=run_loop, daemon=True).start()

# === منوی دکمه‌ای ===
def get_main_menu_keyboard():
    """منوی اصلی با دکمه‌ها"""
    keyboard = [
        ["🧹 پاک کردن حافظه", "ℹ️ درباره"],
        ["🛠 خدمات"]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True, input_field_placeholder="یک گزینه انتخاب کنید...")

def get_services_menu_keyboard():
    """منوی خدمات"""
    keyboard = [
        ["📢 چنل ها", "🔤 ترجمه"],
        ["👨‍🏫 ارتباط با استادان", "📅 کلاس‌های آینده"],
        ["🔙 بازگشت به منوی اصلی"]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True, input_field_placeholder="خدمات نانونت...")

def get_translation_menu_keyboard():
    """منوی ترجمه"""
    keyboard = [
        ["انگلیسی به فارسی", "فارسی به انگلیسی"],
        ["🔙 بازگشت به خدمات"]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True, input_field_placeholder="نوع ترجمه...")

def get_teachers_menu_keyboard():
    """منوی استادان"""
    keyboard = [
        ["💻 دیپارتمنت کامپیوتر", "📚 دیپارتمنت انگلیسی"],
        ["🔙 بازگشت به خدمات"]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True, input_field_placeholder="انتخاب دیپارتمنت...")

def get_upcoming_classes_menu_keyboard():
    """منوی کلاس‌های آینده"""
    keyboard = [
        ["💻 دیپارتمنت کامپیوتر", "📚 دیپارتمنت انگلیسی"],
        ["🔙 بازگشت به خدمات"]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True, input_field_placeholder="انتخاب دیپارتمنت...")

def get_computer_department_menu_keyboard():
    """منوی دیپارتمنت کامپیوتر برای کلاس‌ها"""
    keyboard = [
        ["👩 بخش خانم ها", "👨 بخش آقایان"],
        ["🔙 بازگشت به کلاس‌های آینده"]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True, input_field_placeholder="انتخاب بخش...")

def get_english_department_menu_keyboard():
    """منوی دیپارتمنت انگلیسی برای کلاس‌ها"""
    keyboard = [
        ["👩 بخش خانم ها", "👨 بخش آقایان"],
        ["🔙 بازگشت به کلاس‌های آینده"]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True, input_field_placeholder="انتخاب بخش...")

def get_english_classes_menu_keyboard(gender):
    """منوی کلاس‌های انگلیسی"""
    keyboard = [
        ["💻 کلاس های آنلاین", "🗣 کلاس های SpeakNow"],
        ["📝 کلاس های پری تافل", "🚀 کلاس های استارت"],
        ["🔙 بازگشت به دیپارتمنت انگلیسی"]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True, input_field_placeholder="نوع کلاس...")

def get_speaknow_classes_menu_keyboard():
    """منوی کلاس‌های SpeakNow"""
    keyboard = [
        ["SpeakNow 1", "SpeakNow 2"],
        ["SpeakNow 3", "SpeakNow 4"],
        ["🔙 بازگشت به کلاس های انگلیسی"]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True, input_field_placeholder="سطح SpeakNow...")

def get_computer_classes_menu_keyboard(gender):
    """منوی کلاس‌های کامپیوتر"""
    keyboard = [
        ["🐍 کلاس های برنامه نویسی", "🌐 کلاس های وب توسعه"],
        ["🎨 کلاس های گرافیک", "📊 کلاس های حسابداری"],
        ["📚 کلاس های عمومی", "🔙 بازگشت به دیپارتمنت کامپیوتر"]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True, input_field_placeholder="نوع کلاس...")

def get_programming_classes_menu_keyboard():
    """منوی کلاس‌های برنامه نویسی"""
    keyboard = [
        ["پایتون", "جاوا", "جاوا اسکریپت", "سی پلاس پلاس"],
        ["🔙 بازگشت به کلاس های کامپیوتر"]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True, input_field_placeholder="زبان برنامه نویسی...")

def get_web_development_classes_menu_keyboard():
    """منوی کلاس‌های وب توسعه"""
    keyboard = [
        ["HTML و CSS", "جاوا اسکریپت", "فول استک", "ری اکت"],
        ["🔙 بازگشت به کلاس های کامپیوتر"]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True, input_field_placeholder="موضوع...")

def get_general_classes_menu_keyboard():
    """منوی کلاس‌های عمومی"""
    keyboard = [
        ["ICDL", "IT", "متفرقه"],
        ["🔙 بازگشت به کلاس های کامپیوتر"]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True, input_field_placeholder="موضوع...")

def remove_keyboard():
    """حذف منوی دکمه‌ای"""
    return ReplyKeyboardRemove()

# === تنظیم منو برای ربات ===
async def setup_menu():
    """تنظیم منو برای ربات"""
    commands = [
        BotCommand("start", "شروع کار با ربات"),
        BotCommand("clear", "پاک کردن حافظه مکالمات")
    ]
    await application.bot.set_my_commands(commands)

# === دستورات ===
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    user_id = user.id
    
    # بررسی وجود کاربر در دیتابیس
    existing_user = get_user(user_id)
    
    if existing_user and existing_user.get('first_name') and existing_user.get('first_name') != 'کاربر':
        # کاربر موجود است و نام کامل دارد
        user_name = existing_user.get('first_name')
        user_last_name = existing_user.get('last_name', '')
        full_name = f"{user_name} {user_last_name}".strip()
        
        chat_memory.set_user_name(user_id, user_name)
        
        welcome_msg = f"""سلام {full_name} 👋 

`(Nano Mind)`من ربات هوش مصنوعی نانونت هستم 🌟
خوش برگشتی!

📚 می‌تونم در این زمینه‌ها کمکت کنم:
• آموزش انگلیسی 📖
• برنامه‌نویسی 💻  
• حل مشکلات درسی
• اطلاعات درمورد نانونت

🎯 از منوی پایین می‌تونی از امکانات ربات استفاده کنی!"""
        
        await update.message.reply_text(
            welcome_msg,
            reply_markup=get_main_menu_keyboard(),
            parse_mode='Markdown'
        )
        
    else:
        # کاربر جدید یا نام ندارد - شروع فرآیند ثبت نام
        chat_memory.set_registration_state(user_id, "waiting_for_first_name")
        
        welcome_msg = """👋`(Nano mind)` سلام! خوش اومدی به ربات هوش مصنوعی نانونت! 🌟
 
1️⃣ لطفا اسم خود را وارد کنید
(فقط اسم کوچک، مثال: محمد، محمود)
"""
        
        await update.message.reply_text(
            welcome_msg,
            reply_markup=remove_keyboard(),
            parse_mode='Markdown'
        )

async def about_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """دستور درباره ربات"""
    await send_about_message(update, context)

async def send_about_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ارسال پیام درباره ربات"""
    try:
        # متن درباره ربات با فرمت Markdown
        about_text = """🤖 *NanoMind AI Bot - ربات هوش مصنوعی نانونت*

*فارسی:*
✨ *درباره نانونت:*
نانونت یک آکادمی پیشرو در زمینه آموزش زبان انگلیسی و علوم کامپیوتر در هرات، افغانستان است.و با بهره‌گیری از جدیدترین متدهای آموزشی و فناوری‌های روز، محیطی پویا برای یادگیری ایجاد کرده است.

🏢 *آکادمی:* نانونت (`NanoNet`)
📍 *آدرس:* افغانستان، هرات، چهارراهی امریت
🌐 *وبسایت:* [`www.nanonet.af`](https://www.nanonet.af)

👨‍💻 *تیم سازندگان ربات:*
• امیرمهدی سلطانی [@amirsu01](https://t.me/amirsu01)
• مالک رحمانی [@Malek1921](https://t.me/Malek1921) 
• سید محمد شبیر کاظمی [@DraxionVoid](https://t.me/DraxionVoid)
• عماد گیلانی [@em_gailani552](https://t.me/em_gailani552)

🤝 *مشخصات ربات:*
• نام: `NanoMind` (نانو مایند)
• نسخه: `2.0`
• توسعه‌دهنده: آکادمی نانونت
"""
        
        # بررسی وجود فایل عکس
        image_path = "nano.jpg"
        if os.path.exists(image_path):
            # ارسال عکس با کپشن
            with open(image_path, 'rb') as photo:
                await update.message.reply_photo(
                    photo=photo,
                    caption=about_text,
                    parse_mode='Markdown'
                )
        else:
            # اگر عکس وجود ندارد، فقط متن ارسال شود
            await update.message.reply_text(about_text, parse_mode='Markdown')
            
    except Exception as e:
        print(f"Error in about command: {e}")
        # اگر خطایی رخ داد، فقط متن را ارسال کن
        about_text_fallback = """🤖 *NanoMind AI Bot - ربات هوش مصنوعی نانونت*

*فارسی:*
✨ *درباره نانونت:*
نانونت یک آکادمی پیشرو در زمینه آموزش زبان انگلیسی و علوم کامپیوتر در هرات، افغانستان است. ما با بهره‌گیری از جدیدترین متدهای آموزشی و فناوری‌های روز، محیطی پویا برای یادگیری ایجاد کرده‌ایم.

🎯 *هدف:*
ارائه آموزش‌های باکیفیت در زمینه‌های زبان انگلیسی و کامپیوتر به دانش‌آموزان و دانشجویان

🏢 *آکادمی:* نانونت (`NanoNet`)
📍 *آدرس:* افغانستان، هرات، چهارراهی امریت
🌐 *وبسایت:* [`www.nanonet.af`](https://www.nanonet.af)

🤖 *NanoMind AI Bot - ربات هوش مصنوعی نانونت*

*فارسی:*
✨ *درباره نانونت:*
نانونت یک آکادمی پیشرو در زمینه آموزش زبان انگلیسی و علوم کامپیوتر در هرات، افغانستان است.و با بهره‌گیری از جدیدترین متدهای آموزشی و فناوری‌های روز، محیطی پویا برای یادگیری ایجاد کرده است.

🏢 *آکادمی:* نانونت (`NanoNet`)
📍 *آدرس:* افغانستان، هرات، چهارراهی امریت
🌐 *وبسایت:* [`www.nanonet.af`](https://www.nanonet.af)

👨‍💻 *تیم سازندگان ربات:*
• امیرمهدی سلطانی [@amirsu01](https://t.me/amirsu01)
• مالک رحمانی [@Malek1921](https://t.me/Malek1921) 
• سید محمد شبیر کاظمی [@DraxionVoid](https://t.me/DraxionVoid)
• عماد گیلانی [@em_gailani552](https://t.me/em_gailani552)

🤝 *مشخصات ربات:*
• نام: `NanoMind` (نانو مایند)
• نسخه: `2.0`
• توسعه‌دهنده: آکادمی نانونت

---------------------------------------------------

*English:*
✨ *About NanoNet:*
NanoNet is a leading academy in English language and computer science education in Herat, Afghanistan. We utilize the latest educational methods and modern technologies to create a dynamic learning environment.

🎯 *Goal:*
Providing quality education in English and computer science to students and learners

🏢 *Academy:* `NanoNet`
📍 *Address:* Afghanistan, Herat, Chaharrahi Emarat
🌐 *Website:* [`www.nanonet.af`](https://www.nanonet.af)

👨‍💻 *Bot Development Team:*
• Amir Mahdi Soltani [@amirsu01](https://t.me/amirsu01)
• Malek Rahmani [@Malek1921](https://t.me/Malek1921)
• Syed Mohammad [@DraxionVoid](https://t.me/DraxionVoid)
• Emad Gailani [@em_gailani552](https://t.me/em_gailani552)

🤝 *Bot Specifications:*
• Name: `NanoMind`
• Version: `2.0`
• Developer: `NanoNet Academy`

© 2025 NanoNet Academy (Nano-mind). All rights reserved."""
        await update.message.reply_text(about_text_fallback, parse_mode='Markdown')

async def clear_memory(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    user_name = chat_memory.get_user_name(user_id) or "عزیز"
    
    chat_memory.clear_history(user_id)
    spam_protection.mark_response_sent(user_id)  # ریست وضعیت اسپم
    await update.message.reply_text(
        f"✅ حافظه مکالمات شما پاک شد {user_name}!",
        reply_markup=get_main_menu_keyboard()
    )

# === خدمات ===
async def services_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """منوی خدمات"""
    services_text = """
🛠 *خدمات نانونت*

لطفا یکی از گذینه های زیر را انتخاب نمایید:

📢 *چنل ها* - اطلاعات کانال‌ها و راه‌های ارتباطی نانونت
🔤 *ترجمه* - ترجمه متون انگلیسی و فارسی
👨‍🏫 *ارتباط با استادان* - لیست اساتید نانونت
📅 *کلاس‌های آینده* - مشاهده کلاس‌های پیش‌رو

خدمت مورد نظرت رو انتخاب کن! 😊
    """
    chat_memory.set_menu_state(update.effective_user.id, "services_menu")
    spam_protection.mark_response_sent(update.effective_user.id)  # ریست وضعیت اسپم
    await update.message.reply_text(
        services_text,
        reply_markup=get_services_menu_keyboard(),
        parse_mode='Markdown'
    )

async def channels_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """اطلاعات کانال‌های نانونت"""
    channels_text = """
📢 *کانال‌ها و راه‌های ارتباطی نانونت*

🌐 *وبسایت اصلی:*[`www.nanonet.af`](https://www.nanonet.af)\u200F

🎓 *پورتال دانش اموزان:*[`portal.nanonet.af`](https://portal.nanonet.af)\u200F

📞 *راه‌های ارتباطی:*
• آدرس: افغانستان، هرات، چهارراهی امریت
• تلفن: [شماره تماس]

📱 *شبکه‌های اجتماعی:* [nanonet1](https://t.me/nanonet1)\u200F

💼 *برای همکاری و اطلاعات بیشتر:*
با مدیریت نانونت در ارتباط باشید! 

[@nanonetinfo](https://t.me/nanonetinfo)

🔙 برای بازگشت به منوی خدمات، از دکمه پایین استفاده کنید.
    """
    spam_protection.mark_response_sent(update.effective_user.id)  # ریست وضعیت اسپم
    await update.message.reply_text(
        channels_text,
        reply_markup=get_services_menu_keyboard(),
        parse_mode='Markdown'
    )

async def translation_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """منوی ترجمه"""
    translation_text = """
🔤 *سرویس ترجمه*

لطفا گذینه ترجمه مورد نظر خود را انتخاب کنید

*انگلیسی به فارسی* - متن انگلیسی خود را وارد کنید تا به فارسی ترجمه شود
*فارسی به انگلیسی* - متن فارسی خود را وارد کنید تا به انگلیسی ترجمه شود

نوع ترجمه رو انتخاب کن! 📝
    """
    chat_memory.set_menu_state(update.effective_user.id, "translation_menu")
    spam_protection.mark_response_sent(update.effective_user.id)  # ریست وضعیت اسپم
    await update.message.reply_text(
        translation_text,
        reply_markup=get_translation_menu_keyboard(),
        parse_mode='Markdown'
    )

async def english_to_persian_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ترجمه انگلیسی به فارسی"""
    user_id = update.effective_user.id
    chat_memory.set_translation_state(user_id, "waiting_english_text")
    spam_protection.mark_response_sent(user_id)  # ریست وضعیت اسپم
    
    translation_text = """
➡️ *ترجمه انگلیسی به فارسی*

لطفاً متن انگلیسی خود را ارسال کنید تا آن را به فارسی ترجمه کنم.

📝 *مثال:*
Hello, how are you?
What time is it?
Can you help me?

متن انگلیسی خود را همینجا بنویس... ✍️
    """
    await update.message.reply_text(
        translation_text,
        reply_markup=get_translation_menu_keyboard(),
        parse_mode='Markdown'
    )

async def persian_to_english_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ترجمه فارسی به انگلیسی"""
    user_id = update.effective_user.id
    chat_memory.set_translation_state(user_id, "waiting_persian_text")
    spam_protection.mark_response_sent(user_id)  # ریست وضعیت اسپم
    
    translation_text = """
➡️ *ترجمه فارسی به انگلیسی*

لطفاً متن فارسی خود را ارسال کنید تا آن را به انگلیسی ترجمه کنم.

📝 *مثال:*
سلام، حالتون چطوره؟
ساعت چنده؟
میتونی کمکم کنی؟

متن فارسی خود را همینجا بنویس... ✍️
    """
    await update.message.reply_text(
        translation_text,
        reply_markup=get_translation_menu_keyboard(),
        parse_mode='Markdown'
    )

# === ارتباط با استادان ===
async def teachers_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """منوی ارتباط با استادان"""
    teachers_text = """
👨‍🏫 *ارتباط با استادان نانونت*

لطفاً دیپارتمنت مورد نظر خود را انتخاب کنید:

💻 *دیپارتمنت کامپیوتر* - اساتید بخش کامپیوتر و تکنولوژی
📚 *دیپارتمنت انگلیسی* - اساتید بخش زبان انگلیسی

دیپارتمنت خود را انتخاب کنید تا لیست اساتید را مشاهده کنید. 👇
    """
    chat_memory.set_menu_state(update.effective_user.id, "teachers_menu")
    spam_protection.mark_response_sent(update.effective_user.id)  # ریست وضعیت اسپم
    await update.message.reply_text(
        teachers_text,
        reply_markup=get_teachers_menu_keyboard(),
        parse_mode='Markdown'
    )

async def computer_teachers_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """لیست اساتید دیپارتمنت کامپیوتر"""
    teachers_list = "💻 *اساتید دیپارتمنت کامپیوتر*\n\n"
    
    for teacher in TEACHERS["computer"]:
        teachers_list += f"👤 *نام:* {teacher['name']}\n"
        teachers_list += f"🏴 *نام انگلیسی:* `{teacher['english_name']}`\n"
        teachers_list += f"📱 *آیدی تلگرام:* [{teacher['telegram_id']}](https://t.me/{teacher['telegram_id']})\n"
        teachers_list += "────────────────────\n"
    
    teachers_list += "\n📞 برای ارتباط با اساتید، روی آیدی تلگرام کلیک کنید."
    
    spam_protection.mark_response_sent(update.effective_user.id)  # ریست وضعیت اسپم
    await update.message.reply_text(
        teachers_list,
        reply_markup=get_teachers_menu_keyboard(),
        parse_mode='Markdown'
    )

async def english_teachers_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """لیست اساتید دیپارتمنت انگلیسی"""
    teachers_list = "📚 *اساتید دیپارتمنت انگلیسی*\n\n"
    
    for teacher in TEACHERS["english"]:
        teachers_list += f"👤 *نام:* {teacher['name']}\n"
        teachers_list += f"🏴 *نام انگلیسی:* `{teacher['english_name']}`\n"
        teachers_list += f"📱 *آیدی تلگرام:* [{teacher['telegram_id']}](https://t.me/{teacher['telegram_id']})\n"
        teachers_list += "────────────────────\n"
    
    teachers_list += "\n📞 برای ارتباط با اساتید، روی آیدی تلگرام کلیک کنید."
    
    spam_protection.mark_response_sent(update.effective_user.id)  # ریست وضعیت اسپم
    await update.message.reply_text(
        teachers_list,
        reply_markup=get_teachers_menu_keyboard(),
        parse_mode='Markdown'
    )

# === کلاس‌های آینده ===
async def upcoming_classes_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """منوی کلاس‌های آینده"""
    classes_text = """
📅 *کلاس‌های آینده نانونت*

لطفاً دیپارتمنت مورد نظر خود را انتخاب کنید:

💻 *دیپارتمنت کامپیوتر* - کلاس‌های برنامه‌نویسی، وب، گرافیک و...
📚 *دیپارتمنت انگلیسی* - کلاس‌های آنلاین، اسپیکینگ، تافل و...

دیپارتمنت خود را انتخاب کنید تا کلاس‌های موجود را مشاهده کنید. 👇
    """
    chat_memory.set_menu_state(update.effective_user.id, "upcoming_classes_menu")
    spam_protection.mark_response_sent(update.effective_user.id)  # ریست وضعیت اسپم
    await update.message.reply_text(
        classes_text,
        reply_markup=get_upcoming_classes_menu_keyboard(),
        parse_mode='Markdown'
    )

async def upcoming_classes_computer_department(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """منوی دیپارتمنت کامپیوتر برای کلاس‌ها"""
    computer_text = """
💻 *دیپارتمنت کامپیوتر - کلاس‌های آینده*

لطفاً بخش مورد نظر خود را انتخاب کنید:

👩 *بخش خانم ها* - کلاس‌های مخصوص بانوان
👨 *بخش آقایان* - کلاس‌های مخصوص آقایان

بخش خود را انتخاب کنید تا کلاس‌های موجود را مشاهده کنید. 👇
    """
    chat_memory.set_upcoming_classes_state(update.effective_user.id, "computer_department")
    spam_protection.mark_response_sent(update.effective_user.id)  # ریست وضعیت اسپم
    await update.message.reply_text(
        computer_text,
        reply_markup=get_computer_department_menu_keyboard(),
        parse_mode='Markdown'
    )

async def upcoming_classes_english_department(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """منوی دیپارتمنت انگلیسی برای کلاس‌ها"""
    english_text = """
📚 *دیپارتمنت انگلیسی - کلاس‌های آینده*

لطفاً بخش مورد نظر خود را انتخاب کنید:

👩 *بخش خانم ها* - کلاس‌های مخصوص بانوان
👨 *بخش آقایان* - کلاس‌های مخصوص آقایان

بخش خود را انتخاب کنید تا کلاس‌های موجود را مشاهده کنید. 👇
    """
    chat_memory.set_upcoming_classes_state(update.effective_user.id, "english_department")
    spam_protection.mark_response_sent(update.effective_user.id)  # ریست وضعیت اسپم
    await update.message.reply_text(
        english_text,
        reply_markup=get_english_department_menu_keyboard(),
        parse_mode='Markdown'
    )

async def upcoming_classes_computer_gender(update: Update, context: ContextTypes.DEFAULT_TYPE, gender: str):
    """منوی کلاس‌های کامپیوتر برای جنسیت مشخص"""
    gender_text = "خانم‌ها" if gender == "female" else "آقایان"
    computer_gender_text = f"""
💻 *دیپارتمنت کامپیوتر - بخش {gender_text}*

لطفاً نوع کلاس مورد نظر خود را انتخاب کنید:

🐍 *کلاس های برنامه نویسی* - پایتون، جاوا، جاوااسکریپت و...
🌐 *کلاس های وب توسعه* - HTML, CSS, JavaScript, React و...
🎨 *کلاس های گرافیک* - فتوشاپ، طراحی گرافیک
📊 *کلاس های حسابداری* - حسابداری کویک بوکس
📚 *کلاس های عمومی* - ICDL, IT و کلاس‌های متفرقه

نوع کلاس مورد نظر خود را انتخاب کنید. 👇
    """
    chat_memory.set_upcoming_classes_state(update.effective_user.id, f"computer_{gender}")
    spam_protection.mark_response_sent(update.effective_user.id)  # ریست وضعیت اسپم
    await update.message.reply_text(
        computer_gender_text,
        reply_markup=get_computer_classes_menu_keyboard(gender),
        parse_mode='Markdown'
    )

async def upcoming_classes_english_gender(update: Update, context: ContextTypes.DEFAULT_TYPE, gender: str):
    """منوی کلاس‌های انگلیسی برای جنسیت مشخص"""
    gender_text = "خانم‌ها" if gender == "female" else "آقایان"
    english_gender_text = f"""
📚 *دیپارتمنت انگلیسی - بخش {gender_text}*

لطفاً نوع کلاس مورد نظر خود را انتخاب کنید:

💻 *کلاس های آنلاین* - کلاس‌های آنلاین انگلیسی
🗣 *کلاس های SpeakNow* - دوره‌های SpeakNow
📝 *کلاس های پری تافل* - آمادگی تافل
🚀 *کلاس های استارت* - دوره‌های استارت انگلیسی

نوع کلاس مورد نظر خود را انتخاب کنید. 👇
    """
    chat_memory.set_upcoming_classes_state(update.effective_user.id, f"english_{gender}")
    spam_protection.mark_response_sent(update.effective_user.id)  # ریست وضعیت اسپم
    await update.message.reply_text(
        english_gender_text,
        reply_markup=get_english_classes_menu_keyboard(gender),
        parse_mode='Markdown'
    )

async def upcoming_classes_speaknow(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """منوی کلاس‌های SpeakNow"""
    speaknow_text = """
🗣 *کلاس های SpeakNow*

لطفاً سطح مورد نظر خود را انتخاب کنید:

*SpeakNow 1* - سطح مبتدی
*SpeakNow 2* - سطح متوسط
*SpeakNow 3* - سطح پیشرفته
*SpeakNow 4* - سطح حرفه‌ای

سطح SpeakNow مورد نظر خود را انتخاب کنید. 👇
    """
    current_state = chat_memory.get_upcoming_classes_state(update.effective_user.id)
    chat_memory.set_upcoming_classes_state(update.effective_user.id, f"{current_state}_speaknow")
    spam_protection.mark_response_sent(update.effective_user.id)  # ریست وضعیت اسپم
    await update.message.reply_text(
        speaknow_text,
        reply_markup=get_speaknow_classes_menu_keyboard(),
        parse_mode='Markdown'
    )

async def upcoming_classes_programming(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """منوی کلاس‌های برنامه نویسی"""
    programming_text = """
🐍 *کلاس های برنامه نویسی*

لطفاً زبان برنامه نویسی مورد نظر خود را انتخاب کنید:

*پایتون* - برنامه‌نویسی پایتون
*جاوا* - برنامه‌نویسی جاوا
*جاوا اسکریپت* - برنامه‌نویسی جاوااسکریپت
*سی پلاس پلاس* - برنامه‌نویسی سی‌پلاس‌پلاس

زبان برنامه نویسی مورد نظر خود را انتخاب کنید. 👇
    """
    current_state = chat_memory.get_upcoming_classes_state(update.effective_user.id)
    chat_memory.set_upcoming_classes_state(update.effective_user.id, f"{current_state}_programming")
    spam_protection.mark_response_sent(update.effective_user.id)  # ریست وضعیت اسپم
    await update.message.reply_text(
        programming_text,
        reply_markup=get_programming_classes_menu_keyboard(),
        parse_mode='Markdown'
    )

async def upcoming_classes_web_development(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """منوی کلاس‌های وب توسعه"""
    web_text = """
🌐 *کلاس های وب توسعه*

لطفاً موضوع مورد نظر خود را انتخاب کنید:

*HTML و CSS* - طراحی وب
*جاوا اسکریپت* - برنامه‌نویسی وب
*فول استک* - توسعه فول استک
*ری اکت* - فریمورک React

موضوع مورد نظر خود را انتخاب کنید. 👇
    """
    current_state = chat_memory.get_upcoming_classes_state(update.effective_user.id)
    chat_memory.set_upcoming_classes_state(update.effective_user.id, f"{current_state}_web_development")
    spam_protection.mark_response_sent(update.effective_user.id)  # ریست وضعیت اسپم
    await update.message.reply_text(
        web_text,
        reply_markup=get_web_development_classes_menu_keyboard(),
        parse_mode='Markdown'
    )

async def upcoming_classes_general(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """منوی کلاس‌های عمومی"""
    general_text = """
📚 *کلاس های عمومی کامپیوتر*

لطفاً موضوع مورد نظر خود را انتخاب کنید:

*ICDL* - مهارت‌های هفتگانه ICDL
*IT* - مبانی IT و شبکه
*متفرقه* - سایر کلاس‌های عمومی کامپیوتر

موضوع مورد نظر خود را انتخاب کنید. 👇
    """
    current_state = chat_memory.get_upcoming_classes_state(update.effective_user.id)
    chat_memory.set_upcoming_classes_state(update.effective_user.id, f"{current_state}_general")
    spam_protection.mark_response_sent(update.effective_user.id)  # ریست وضعیت اسپم
    await update.message.reply_text(
        general_text,
        reply_markup=get_general_classes_menu_keyboard(),
        parse_mode='Markdown'
    )

# === نمایش جزئیات کلاس - نسخه کاملاً اصلاح شده ===
async def show_class_details(update: Update, context: ContextTypes.DEFAULT_TYPE, class_type: str, class_name: str, subclass: str = None):
    """نمایش جزئیات کلاس - نسخه بهبود یافته"""
    try:
        user_id = update.effective_user.id
        current_state = chat_memory.get_upcoming_classes_state(user_id)
        
        print(f"🔍 Searching for classes - State: {current_state}, Type: {class_type}, Name: {class_name}, Subclass: {subclass}")
        
        # استخراج اطلاعات از state
        if current_state:
            parts = current_state.split('_')
            if len(parts) >= 2:
                category = parts[0]  # computer یا english
                gender = parts[1]   # female یا male
                
                # دریافت کلاس‌ها از دیتابیس
                classes = get_classes_by_category(
                    category=category,
                    gender=gender,
                    class_type=class_type,
                    subclass=subclass
                )
                
                print(f"📊 Found {len(classes)} classes in database")
                
                if classes:
                    # نمایش تمام کلاس‌های پیدا شده
                    for i, class_data in enumerate(classes):
                        image_url = class_data.get('image_url', '')
                        description = class_data.get('description', '')
                        start_date = class_data.get('start_date', '')
                        
                        # ساخت پیام کامل برای کلاس
                        class_message = f"📚 *{class_name}*\n\n{description}"
                        
                        if start_date:
                            class_message += f"\n\n📅 *تاریخ شروع:* {start_date}"
                        
                        class_message += "\n\nبرای ثبت‌نام با مدیریت تماس بگیرید."
                        
                        if image_url and image_url.strip():
                            try:
                                # ارسال عکس با کپشن
                                await update.message.reply_photo(
                                    photo=image_url,
                                    caption=class_message,
                                    parse_mode='Markdown'
                                )
                            except Exception as photo_error:
                                print(f"❌ Error sending photo: {photo_error}")
                                # اگر ارسال عکس با خطا مواجه شد، فقط متن ارسال شود
                                await update.message.reply_text(
                                    class_message,
                                    parse_mode='Markdown'
                                )
                        else:
                            # اگر عکس ندارد، فقط متن ارسال شود
                            await update.message.reply_text(
                                class_message,
                                parse_mode='Markdown'
                            )
                        
                        # اگر بیش از یک کلاس وجود دارد، بین آنها فاصله بینداز
                        if i < len(classes) - 1:
                            await asyncio.sleep(0.5)
                    
                    spam_protection.mark_response_sent(user_id)  # ریست وضعیت اسپم
                    return
        
        # اگر کلاس در دیتابیس پیدا نشد، از اطلاعات نمونه استفاده کن
        print("📝 No classes found in database, using sample data")
        class_details = {
            "پایتون": "🐍 *کلاس پایتون*\n\n📅 شروع: به زودی\n⏰ مدت: 3 ماه\n💰 هزینه: تماس بگیرید\n📝 پیش‌نیاز: ندارد\n\nبرای ثبت‌نام با مدیریت تماس بگیرید.",
            "جاوا": "☕ *کلاس جاوا*\n\n📅 شروع: به زودی\n⏰ مدت: 4 ماه\n💰 هزینه: تماس بگیرید\n📝 پیش‌نیاز: آشنایی با برنامه‌نویسی\n\nبرای ثبت‌نام با مدیریت تماس بگیرید.",
            "HTML و CSS": "🎨 *کلاس HTML و CSS*\n\n📅 شروع: به زودی\n⏰ مدت: 2 ماه\n💰 هزینه: تماس بگیرید\n📝 پیش‌نیاز: ندارد\n\nبرای ثبت‌نام با مدیریت تماس بگیرید.",
            "SpeakNow 1": "🗣 *کلاس SpeakNow 1*\n\n📅 شروع: به زودی\n⏰ مدت: 2 ماه\n💰 هزینه: تماس بگیرید\n📝 سطح: مبتدی\n\nبرای ثبت‌نام با مدیریت تماس بگیرید.",
            "SpeakNow 2": "🗣 *کلاس SpeakNow 2*\n\n📅 شروع: به زودی\n⏰ مدت: 2 ماه\n💰 هزینه: تماس بگیرید\n📝 سطح: متوسط\n\nبرای ثبت‌نام با مدیریت تماس بگیرید.",
            "SpeakNow 3": "🗣 *کلاس SpeakNow 3*\n\n📅 شروع: به زودی\n⏰ مدت: 2 ماه\n💰 هزینه: تماس بگیرید\n📝 سطح: پیشرفته\n\nبرای ثبت‌نام با مدیریت تماس بگیرید.",
            "SpeakNow 4": "🗣 *کلاس SpeakNow 4*\n\n📅 شروع: به زودی\n⏰ مدت: 2 ماه\n💰 هزینه: تماس بگیرید\n📝 سطح: حرفه‌ای\n\nبرای ثبت‌نام با مدیریت تماس بگیرید.",
            "کلاس های گرافیک": "🎨 *کلاس های گرافیک*\n\n📅 شروع: به زودی\n⏰ مدت: 2 ماه\n💰 هزینه: تماس بگیرید\n📝 پیش‌نیاز: ندارد\n\nبرای ثبت‌نام با مدیریت تماس بگیرید.",
            "حسابداری کویک بوکس": "📊 *حسابداری کویک بوکس*\n\n📅 شروع: به زودی\n⏰ مدت: 3 ماه\n💰 هزینه: تماس بگیرید\n📝 پیش‌نیاز: ندارد\n\nبرای ثبت‌نام با مدیریت تماس بگیرید.",
            "کلاس های آنلاین انگلیسی": "💻 *کلاس های آنلاین انگلیسی*\n\n📅 شروع: به زودی\n⏰ مدت: 2 ماه\n💰 هزینه: تماس بگیرید\n📝 سطح: مبتدی تا پیشرفته\n\nبرای ثبت‌نام با مدیریت تماس بگیرید.",
            "پری تافل مقدماتی": "📝 *پری تافل مقدماتی*\n\n📅 شروع: به زودی\n⏰ مدت: 3 ماه\n💰 هزینه: تماس بگیرید\n📝 پیش‌نیاز: سطح متوسط انگلیسی\n\nبرای ثبت‌نام با مدیریت تماس بگیرید.",
            "استارت انگلیسی": "🚀 *استارت انگلیسی*\n\n📅 شروع: به زودی\n⏰ مدت: 2 ماه\n💰 هزینه: تماس بگیرید\n📝 سطح: کاملاً مبتدی\n\nبرای ثبت‌نام با مدیریت تماس بگیرید."
        }
        
        details = class_details.get(class_name, f"📚 *{class_name}*\n\nجزئیات این کلاس به زودی اضافه خواهد شد.\n\nبرای اطلاعات بیشتر با مدیریت تماس بگیرید.")
        
        spam_protection.mark_response_sent(user_id)  # ریست وضعیت اسپم
        await update.message.reply_text(
            details,
            parse_mode='Markdown'
        )
        
    except Exception as e:
        print(f"❌ Error showing class details: {e}")
        spam_protection.mark_response_sent(update.effective_user.id)  # ریست وضعیت اسپم
        await update.message.reply_text(
            f"📚 *{class_name}*\n\nجزئیات این کلاس به زودی اضافه خواهد شد.\n\nبرای اطلاعات بیشتر با مدیریت تماس بگیرید.",
            parse_mode='Markdown'
        )

# === پردازش ثبت نام ===
async def handle_registration(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    user_id = user.id
    user_message = update.message.text
    
    registration_state = chat_memory.get_registration_state(user_id)
    
    if registration_state == "waiting_for_first_name":
        # ذخیره نام و درخواست فامیلی
        first_name = user_message.strip()
        
        # بررسی که نام خالی نباشد
        if not first_name or len(first_name) < 2:
            await update.message.reply_text("⚠️ لطفاً یک نام معتبر وارد کنید (حداقل ۲ حرف):")
            return
        
        # ذخیره نام موقت در context
        context.user_data['temp_first_name'] = first_name
        chat_memory.set_registration_state(user_id, "waiting_for_last_name")
        
        spam_protection.mark_response_sent(user_id)  # ریست وضعیت اسپم
        await update.message.reply_text(
            f"✅ بسیار عالی! نام `{first_name}` ثبت شد.\n\n"
            f"2️⃣ حالا لطفا تخلص خود را وارد کنید\n"
            f"(مثلاً: محمدی، احمدی، کریمی)",
            parse_mode='Markdown'
        )
        
    elif registration_state == "waiting_for_last_name":
        # ذخیره فامیلی و تکمیل ثبت نام
        last_name = user_message.strip()
        first_name = context.user_data.get('temp_first_name', '')
        
        # بررسی که فامیلی خالی نباشد
        if not last_name or len(last_name) < 2:
            await update.message.reply_text("⚠️ لطفاً یک تخلص معتبر وارد کنید (حداقل ۲ حرف):")
            return
        
        # ثبت کاربر در دیتابیس
        existing_user = get_user(user_id)
        
        if existing_user:
            # به‌روزرسانی کاربر موجود
            result = update_user_name(user_id, first_name, last_name)
        else:
            # ایجاد کاربر جدید
            user_data = {
                "user_id": user_id,
                "username": user.username or "",
                "first_name": first_name,
                "last_name": last_name
            }
            result = add_user(user_data)
        
        if result:
            chat_memory.set_user_name(user_id, first_name)
            chat_memory.clear_registration_state(user_id)
            
            full_name = f"{first_name} {last_name}"
            
            completion_msg = f"""🎉 *ثبت نام تکمیل شد!*

✅ اطلاعات شما با موفقیت ثبت شد:
*نام کامل:* `{full_name}`

سلام {first_name} 👋 
`(Nano mind)`من ربات هوش مصنوعی نانونت هستم 🌟
خیلی خوشحالم که باهات آشنا شدم!

📚 از این به بعد می‌تونم در این زمینه‌ها کمکت کنم:
• آموزش انگلیسی 📖
• برنامه‌نویسی 💻  
• حل مشکلات درسی
• سوال درمورد نانونت

🎯 از منوی پایین می‌تونی از امکانات ربات استفاده کنی!"""
            
            spam_protection.mark_response_sent(user_id)  # ریست وضعیت اسپم
            await update.message.reply_text(
                completion_msg,
                reply_markup=get_main_menu_keyboard(),
                parse_mode='Markdown'
            )
        else:
            await update.message.reply_text(
                "⚠️ متأسفانه در ثبت اطلاعات مشکلی پیش آمد. لطفاً دوباره /start را بزنید."
            )

# === پردازش دکمه‌های منو ===
async def handle_menu_buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """پردازش کلیک روی دکمه‌های منو"""
    user_message = update.message.text
    user_id = update.effective_user.id
    
    # ریست وضعیت اسپم برای کلیک روی دکمه‌های منو
    spam_protection.mark_response_sent(user_id)
    
    if user_message == "🧹 پاک کردن حافظه":
        await clear_memory(update, context)
    
    elif user_message == "ℹ️ درباره":
        await send_about_message(update, context)
    
    elif user_message == "🛠 خدمات":
        await services_command(update, context)
    
    elif user_message == "📢 چنل ها":
        await channels_command(update, context)
    
    elif user_message == "🔤 ترجمه":
        await translation_command(update, context)
    
    elif user_message == "👨‍🏫 ارتباط با استادان":
        await teachers_command(update, context)
    
    elif user_message == "📅 کلاس‌های آینده":
        await upcoming_classes_command(update, context)
    
    elif user_message == "💻 دیپارتمنت کامپیوتر":
        current_menu = chat_memory.get_menu_state(user_id)
        if current_menu == "upcoming_classes_menu":
            await upcoming_classes_computer_department(update, context)
        else:
            await computer_teachers_command(update, context)
    
    elif user_message == "📚 دیپارتمنت انگلیسی":
        current_menu = chat_memory.get_menu_state(user_id)
        if current_menu == "upcoming_classes_menu":
            await upcoming_classes_english_department(update, context)
        else:
            await english_teachers_command(update, context)
    
    elif user_message == "👩 بخش خانم ها":
        current_state = chat_memory.get_upcoming_classes_state(user_id)
        if current_state == "computer_department":
            await upcoming_classes_computer_gender(update, context, "female")
        elif current_state == "english_department":
            await upcoming_classes_english_gender(update, context, "female")
    
    elif user_message == "👨 بخش آقایان":
        current_state = chat_memory.get_upcoming_classes_state(user_id)
        if current_state == "computer_department":
            await upcoming_classes_computer_gender(update, context, "male")
        elif current_state == "english_department":
            await upcoming_classes_english_gender(update, context, "male")
    
    elif user_message == "🐍 کلاس های برنامه نویسی":
        await upcoming_classes_programming(update, context)
    
    elif user_message == "🌐 کلاس های وب توسعه":
        await upcoming_classes_web_development(update, context)
    
    elif user_message == "🎨 کلاس های گرافیک":
        await show_class_details(update, context, "graphics", "کلاس های گرافیک")
    
    elif user_message == "📊 کلاس های حسابداری":
        await show_class_details(update, context, "accounting", "حسابداری کویک بوکس")
    
    elif user_message == "📚 کلاس های عمومی":
        await upcoming_classes_general(update, context)
    
    elif user_message == "💻 کلاس های آنلاین":
        await show_class_details(update, context, "online", "کلاس های آنلاین انگلیسی")
    
    elif user_message == "🗣 کلاس های SpeakNow":
        await upcoming_classes_speaknow(update, context)
    
    elif user_message == "📝 کلاس های پری تافل":
        await show_class_details(update, context, "pre_toefl", "پری تافل مقدماتی")
    
    elif user_message == "🚀 کلاس های استارت":
        await show_class_details(update, context, "start", "استارت انگلیسی")
    
    elif user_message in ["پایتون", "جاوا", "جاوا اسکریپت", "سی پلاس پلاس"]:
        await show_class_details(update, context, "programming", user_message)
    
    elif user_message in ["HTML و CSS", "فول استک", "ری اکت"]:
        await show_class_details(update, context, "web_development", user_message)
    
    elif user_message in ["ICDL", "IT", "متفرقه"]:
        await show_class_details(update, context, "general", user_message)
    
    elif user_message in ["SpeakNow 1", "SpeakNow 2", "SpeakNow 3", "SpeakNow 4"]:
        await show_class_details(update, context, "speaknow", user_message, user_message)
    
    elif user_message == "انگلیسی به فارسی":
        await english_to_persian_command(update, context)
    
    elif user_message == "فارسی به انگلیسی":
        await persian_to_english_command(update, context)
    
    elif user_message == "🔙 بازگشت به منوی اصلی":
        chat_memory.clear_menu_state(user_id)
        chat_memory.clear_translation_state(user_id)
        chat_memory.clear_upcoming_classes_state(user_id)
        await update.message.reply_text(
            "🔙 به منوی اصلی بازگشتید!",
            reply_markup=get_main_menu_keyboard()
        )
    
    elif user_message == "🔙 بازگشت به خدمات":
        chat_memory.set_menu_state(user_id, "services_menu")
        chat_memory.clear_translation_state(user_id)
        chat_memory.clear_upcoming_classes_state(user_id)
        await services_command(update, context)
    
    elif user_message == "🔙 بازگشت به کلاس‌های آینده":
        chat_memory.set_menu_state(user_id, "upcoming_classes_menu")
        chat_memory.clear_upcoming_classes_state(user_id)
        await upcoming_classes_command(update, context)
    
    elif user_message == "🔙 بازگشت به دیپارتمنت کامپیوتر":
        chat_memory.set_upcoming_classes_state(user_id, "computer_department")
        await upcoming_classes_computer_department(update, context)
    
    elif user_message == "🔙 بازگشت به دیپارتمنت انگلیسی":
        chat_memory.set_upcoming_classes_state(user_id, "english_department")
        await upcoming_classes_english_department(update, context)
    
    elif user_message == "🔙 بازگشت به کلاس های کامپیوتر":
        current_state = chat_memory.get_upcoming_classes_state(user_id)
        if current_state and "computer" in current_state:
            gender = current_state.split("_")[1] if "_" in current_state else "female"
            await upcoming_classes_computer_gender(update, context, gender)
    
    elif user_message == "🔙 بازگشت به کلاس های انگلیسی":
        current_state = chat_memory.get_upcoming_classes_state(user_id)
        if current_state and "english" in current_state:
            gender = current_state.split("_")[1] if "_" in current_state else "female"
            await upcoming_classes_english_gender(update, context, gender)

# === پردازش ترجمه ===
async def handle_translation(update: Update, context: ContextTypes.DEFAULT_TYPE, user_message: str):
    """پردازش متن برای ترجمه"""
    user_id = update.effective_user.id
    translation_state = chat_memory.get_translation_state(user_id)
    
    if translation_state == "waiting_english_text":
        # ترجمه انگلیسی به فارسی
        if not user_message.strip():
            await update.message.reply_text(
                "⚠️ متنی دریافت نشد. لطفاً متن انگلیسی خود را ارسال کنید.",
                reply_markup=get_translation_menu_keyboard()
            )
            return
        
        translation_prompt = f"""
لطفاً این متن انگلیسی را به فارسی ترجمه کن. فقط ترجمه را ارائه بده بدون توضیح اضافه:

متن انگلیسی: {user_message}

ترجمه فارسی:
"""
        
        # نمایش وضعیت "در حال تایپ"
        await context.bot.send_chat_action(
            chat_id=update.effective_chat.id, 
            action="typing"
        )
        
        try:
            response = model.generate_content(translation_prompt)
            translation_result = response.text
            
            await update.message.reply_text(
                f"➡️ *ترجمه:*\n\n{translation_result}\n\n💡 برای ترجمه متن دیگر، از منوی ترجمه استفاده کنید.",
                reply_markup=get_translation_menu_keyboard(),
                parse_mode='Markdown'
            )
            
            # غیرفعال کردن حالت ترجمه بعد از انجام ترجمه
            chat_memory.clear_translation_state(user_id)
            spam_protection.mark_response_sent(user_id)  # ریست وضعیت اسپم
            
        except Exception as e:
            print(f"Translation error: {e}")
            await update.message.reply_text(
                "⚠️ خطا در ترجمه. لطفاً دوباره تلاش کنید.",
                reply_markup=get_translation_menu_keyboard()
            )
    
    elif translation_state == "waiting_persian_text":
        # ترجمه فارسی به انگلیسی
        if not user_message.strip():
            await update.message.reply_text(
                "⚠️ متنی دریافت نشد. لطفاً متن فارسی خود را ارسال کنید.",
                reply_markup=get_translation_menu_keyboard()
            )
            return
        
        translation_prompt = f"""
لطفاً این متن فارسی را به انگلیسی ترجمه کن. فقط ترجمه را ارائه بده بدون توضیح اضافه:

متن فارسی: {user_message}

ترجمه انگلیسی:
"""
        
        # نمایش وضعیت "در حال تایپ"
        await context.bot.send_chat_action(
            chat_id=update.effective_chat.id, 
            action="typing"
        )
        
        try:
            response = model.generate_content(translation_prompt)
            translation_result = response.text
            
            await update.message.reply_text(
                f"➡️ *Translation:*\n\n{translation_result}\n\n💡 برای ترجمه متن دیگر، از منوی ترجمه استفاده کنید.",
                reply_markup=get_translation_menu_keyboard(),
                parse_mode='Markdown'
            )
            
            # غیرفعال کردن حالت ترجمه بعد از انجام ترجمه
            chat_memory.clear_translation_state(user_id)
            spam_protection.mark_response_sent(user_id)  # ریست وضعیت اسپم
            
        except Exception as e:
            print(f"Translation error: {e}")
            await update.message.reply_text(
                "⚠️ خطا در ترجمه. لطفاً دوباره تلاش کنید.",
                reply_markup=get_translation_menu_keyboard()
            )

# === پاسخ به پیام‌های عادی ===
async def chat_response(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_message = update.message.text
    user_id = update.effective_user.id
    
    # بررسی جلوگیری از اسپم
    if not spam_protection.can_send_message(user_id):
        if spam_protection.send_warning(user_id):
            await update.message.reply_text(
                "⏳ لطفاً صبر کنید تا پاسخ سوال قبلی شما داده شود. سپس سوال بعدی را بپرسید.\n\n"
                "⚠️ پیام پی در پی ارسال نکنید تا ربات بتواند به درستی پاسخ دهد.",
                reply_markup=get_main_menu_keyboard()
            )
        return
    
    # بررسی اگر کاربر در حال ثبت نام است
    registration_state = chat_memory.get_registration_state(user_id)
    if registration_state:
        await handle_registration(update, context)
        return
    
    # بررسی وضعیت ترجمه
    translation_state = chat_memory.get_translation_state(user_id)
    if translation_state in ["waiting_english_text", "waiting_persian_text"]:
        await handle_translation(update, context, user_message)
        return
    
    # بررسی اگر کاربر روی دکمه منو کلیک کرده
    menu_buttons = [
        "🧹 پاک کردن حافظه", "ℹ️ درباره", "🛠 خدمات",
        "📢 چنل ها", "🔤 ترجمه", "👨‍🏫 ارتباط با استادان", "📅 کلاس‌های آینده",
        "💻 دیپارتمنت کامپیوتر", "📚 دیپارتمنت انگلیسی",
        "👩 بخش خانم ها", "👨 بخش آقایان",
        "🐍 کلاس های برنامه نویسی", "🌐 کلاس های وب توسعه", "🎨 کلاس های گرافیک",
        "📊 کلاس های حسابداری", "📚 کلاس های عمومی",
        "💻 کلاس های آنلاین", "🗣 کلاس های SpeakNow", "📝 کلاس های پری تافل", "🚀 کلاس های استارت",
        "پایتون", "جاوا", "جاوا اسکریپت", "سی پلاس پلاس",
        "HTML و CSS", "فول استک", "ری اکت",
        "ICDL", "IT", "متفرقه",
        "SpeakNow 1", "SpeakNow 2", "SpeakNow 3", "SpeakNow 4",
        "انگلیسی به فارسی", "فارسی به انگلیسی", 
        "🔙 بازگشت به منوی اصلی", "🔙 بازگشت به خدمات", 
        "🔙 بازگشت به کلاس‌های آینده", "🔙 بازگشت به دیپارتمنت کامپیوتر",
        "🔙 بازگشت به دیپارتمنت انگلیسی", "🔙 بازگشت به کلاس های کامپیوتر",
        "🔙 بازگشت به کلاس های انگلیسی"
    ]
    if user_message in menu_buttons:
        await handle_menu_buttons(update, context)
        return
    
    # بررسی اگر کاربر در منوی خدمات یا ترجمه یا استادان است
    menu_state = chat_memory.get_menu_state(user_id)
    if menu_state in ["services_menu", "translation_menu", "teachers_menu", "upcoming_classes_menu"]:
        await update.message.reply_text(
            "⚠️ لطفاً از منو خارج شوید تا بتوانید با nano mind چت کنید.\n"
            "از دکمه‌های '🔙 بازگشت به منوی اصلی' استفاده کنید.",
            reply_markup=get_services_menu_keyboard() if menu_state == "services_menu" else 
                        get_translation_menu_keyboard() if menu_state == "translation_menu" else
                        get_teachers_menu_keyboard() if menu_state == "teachers_menu" else
                        get_upcoming_classes_menu_keyboard()
        )
        return
    
    # دریافت نام کاربر از کش
    user_name = chat_memory.get_user_name(user_id)
    
    # اگر نام کاربر در کش نیست، از دیتابیس بگیر
    if not user_name:
        existing_user = get_user(user_id)
        if existing_user and existing_user.get('first_name'):
            user_name = existing_user['first_name']
            chat_memory.set_user_name(user_id, user_name)
        else:
            # اگر کاربر ثبت نام نکرده، به فرآیند ثبت نام هدایت شود
            await update.message.reply_text(
                "👋 برای استفاده از ربات، لطفاً اول ثبت نام کنید:\n"
                "دستور /start را بزنید"
            )
            return
    
    # نمایش وضعیت "در حال تایپ"
    await context.bot.send_chat_action(
        chat_id=update.effective_chat.id, 
        action="typing"
    )
    
    # ذخیره پیام کاربر
    chat_memory.add_message(user_id, "user", user_message)
    
    try:
        # ساخت پرامپت شخصی‌سازی شده با نام کاربر
        personalized_prompt = f"""
{prompt_text}

اطلاعات کاربر:
- نام کاربر: {user_name}
- به کاربر سلام نکن فقط از اسمش استفاده کن با اسمش سلام نکن
- این نام را همیشه در پاسخ‌هایت استفاده کن
- اگر جوابت طولانی هست برای خوانایی بهتر متن اندنت بزن و برو به خط بعدی نسبت به متن تا متن خوانایی بیشتری داشته باشد
سوال کاربر {user_name}: {user_message}
"""
        
        # نمایش وضعیت "در حال ضبط صدا" (برای پردازش)
        await context.bot.send_chat_action(
            chat_id=update.effective_chat.id, 
            action="record_voice"
        )
        
        # ساخت تاریخچه برای Gemini
        full_history = [{'role': 'user', 'parts': personalized_prompt}]
        full_history.extend(chat_memory.get_formatted_history(user_id))
        
        # ایجاد چت با تاریخچه
        chat = model.start_chat(history=full_history)
        response = chat.send_message(user_message)
        ai_reply = response.text
        
        # نمایش وضعیت "در حال تایپ" دوباره قبل از ارسال پاسخ
        await context.bot.send_chat_action(
            chat_id=update.effective_chat.id, 
            action="typing"
        )
        
        # ذخیره پاسخ ربات
        chat_memory.add_message(user_id, "assistant", ai_reply)
        
        await update.message.reply_text(
            ai_reply,
            reply_markup=get_main_menu_keyboard()
        )
        
        # علامت گذاری اینکه پاسخ ارسال شد
        spam_protection.mark_response_sent(user_id)
        
    except Exception as e:
        print(f"Error: {e}")
        user_name = chat_memory.get_user_name(user_id) or "عزیز"
        await update.message.reply_text(
            f"⚠️ {user_name}، خطایی رخ داد، لطفاً دوباره تلاش کنید.",
            reply_markup=get_main_menu_keyboard()
        )
        # حتی در صورت خطا هم وضعیت اسپم را ریست کن
        spam_protection.mark_response_sent(user_id)

# === اضافه کردن هندلرها ===
application.add_handler(CommandHandler("start", start))
application.add_handler(CommandHandler("clear", clear_memory))
application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, chat_response))

# === روت اصلی برای حل مشکل 404 ===
@app.route('/')
def index():
    """صفحه اصلی با لینک‌های موجود"""
    return """
    <!DOCTYPE html>
    <html>
    <head>
        <title>NanoNet AI Bot</title>
        <meta charset="utf-8">
        <style>
            body { font-family: Arial, sans-serif; margin: 40px; }
            h1 { color: #333; }
            ul { list-style-type: none; padding: 0; }
            li { margin: 10px 0; }
            a { text-decoration: none; color: #007bff; font-size: 18px; }
            a:hover { color: #0056b3; }
        </style>
    </head>
    <body>
        <h1>🤖 NanoNet AI Bot - ربات هوش مصنوعی نانونت</h1>
        <p>ربات فعال است و در حال اجرا می‌باشد.</p>
        
        <h2>📊 صفحات موجود:</h2>
        <ul>
            <li>📋 <a href="/users">لیست کاربران</a></li>
            <li>📚 <a href="/api/upcoming_classes">کلاس‌های آینده</a></li>
            <li>❤️ <a href="/health">بررسی سلامت</a></li>
            <li>🔗 <a href="/set_webhook">تنظیم وب‌هوک</a></li>
        </ul>
        
        <h2>🔗 لینک‌های مفید:</h2>
        <ul>
            <li>🌐 <a href="https://www.nanonet.af" target="_blank">وبسایت نانونت</a></li>
            <li>📱 <a href="https://t.me/nanonet1" target="_blank">کانال تلگرام نانونت</a></li>
        </ul>
        
        <p>🔄 ربات در پس‌زمینه در حال اجرا است و پیام‌ها را پردازش می‌کند.</p>
    </body>
    </html>
    """

# === API برای دریافت کاربران ===
@app.route('/users')
def get_all_users_route():
    """دریافت لیست تمام کاربران ثبت‌نام شده"""
    try:
        users = get_all_users()
        return jsonify({
            "success": True,
            "count": len(users),
            "users": users
        })
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500

# === API برای دریافت کلاس‌های آینده ===
@app.route('/api/upcoming_classes')
def get_upcoming_classes_route():
    """دریافت لیست کلاس‌های آینده"""
    try:
        classes = get_upcoming_classes()
        return jsonify({
            "success": True,
            "count": len(classes),
            "classes": classes
        })
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500

# === API برای دریافت تاریخچه مکالمات ===
@app.route('/api/chat_history/<user_id>')
def get_chat_history(user_id):
    try:
        history = chat_memory.get_history(int(user_id))
        return jsonify({
            "user_id": user_id,
            "history": history,
            "count": len(history)
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 400

# === Endpoint سلامت برای UptimeRobot ===
@app.route('/health')
def health_check():
    return jsonify({
        'status': 'healthy',
        'service': 'NanoNet AI Bot',
        'timestamp': datetime.now().isoformat()
    }), 200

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
        return jsonify({
            "success": True,
            "message": "Webhook set successfully",
            "webhook_url": webhook_url
        })
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500

# === راه‌اندازی ===
async def init_application():
    await application.initialize()
    await application.start()
    await setup_menu()  # تنظیم منو بعد از راه‌اندازی

asyncio.run_coroutine_threadsafe(init_application(), loop)

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 10000))
    print(f"🚀 Starting server on port {port}")
    app.run(host='0.0.0.0', port=port)