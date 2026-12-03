"""نظام رعاية السيارات — Car Care System.

Helps drivers find trusted maintenance centers and spare-parts shops in their area, read each center's
services, working hours and ratings, and contact it. It also spreads awareness of preventive maintenance:
tips, a dashboard warning-lights guide and «جراجي», where a driver logs their car's services and sees what
is due next. Users can suggest a center; the admin adds centers (maintenance and spare parts), reviews the
suggestions, writes the tips and manages users and reviews.
The whole backend is in this file: settings, database, helpers and routes.

    python app.py      # creates database.db on the first run and starts the site

The admin account is created automatically:  admin@gmail.com / 12345
"""
from flask import Flask, render_template, request, redirect, url_for, session, flash, abort, g
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime, date, timedelta
from functools import wraps
from urllib.parse import quote
import sqlite3
import secrets
import uuid
import os
import re

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, 'static', 'uploads')

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'car-care-change-this-secret-key')
app.config['MAX_CONTENT_LENGTH'] = 5 * 1024 * 1024      # center photos up to 5 MB
DATABASE = os.environ.get('DATABASE_PATH', os.path.join(BASE_DIR, 'database.db'))

SITE = {'name': 'نظام رعاية السيارات', 'short_name': 'عربيتي', 'tagline': 'صيانة وقائية ومراكز موثوقة جنبك'}

ADMIN_EMAIL = 'admin@gmail.com'
ADMIN_PASSWORD = '12345'
PASSWORD_MIN = 6
IMAGE_TYPES = {'png', 'jpg', 'jpeg', 'webp', 'gif'}

# The two kinds of centers in the analysis: maintenance centers (D2) and spare-parts shops (D3).
KINDS = {'service': 'مركز صيانة', 'parts': 'قطع غيار'}
KIND_ICONS = {'service': 'fa-tools', 'parts': 'fa-cogs'}
AREAS = ['مدينة نصر', 'مصر الجديدة', 'المعادي', 'الزمالك', 'وسط البلد', 'الدقي', 'المهندسين', 'التجمع الخامس',
         'الشيخ زايد', '6 أكتوبر', 'حلوان', 'الإسكندرية']
BRANDS = ['تويوتا', 'هيونداي', 'كيا', 'نيسان', 'شيفروليه', 'رينو', 'بيجو', 'فيات', 'سكودا', 'ميتسوبيشي',
          'إم جي', 'شيري', 'مرسيدس', 'بي إم دبليو']
ALL_BRANDS = 'كل الماركات'
WEEKDAYS = ['الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس', 'الجمعة', 'السبت', 'الأحد']   # Python's weekday() order
PRICE_LEVELS = {1: 'اقتصادي', 2: 'متوسط', 3: 'مميز'}
REQUEST_STATUSES = {'pending': 'تحت المراجعة', 'added': 'اتضاف', 'rejected': 'مرفوض'}
SORTS = {'rating': 'الأعلى تقييمًا', 'reviews': 'الأكثر تقييمات', 'name': 'بالاسم', 'new': 'الأحدث'}
CATEGORY_ICONS = ['fa-cogs', 'fa-bolt', 'fa-spray-can', 'fa-snowflake', 'fa-circle-notch', 'fa-oil-can', 'fa-soap',
                  'fa-laptop-medical', 'fa-car-battery', 'fa-car', 'fa-wrench', 'fa-tools', 'fa-tachometer-alt', 'fa-key']
TIP_TOPICS = {'periodic': 'الصيانة الدورية', 'safety': 'السلامة على الطريق', 'save': 'وفّر فلوسك', 'seasons': 'الصيف والشتا'}
TIP_ICONS = ['fa-oil-can', 'fa-car-crash', 'fa-piggy-bank', 'fa-sun', 'fa-snowflake', 'fa-road', 'fa-car-battery',
             'fa-tachometer-alt', 'fa-tint', 'fa-lightbulb']
ARABIC_MONTHS = ['يناير', 'فبراير', 'مارس', 'أبريل', 'مايو', 'يونيو', 'يوليو',
                 'أغسطس', 'سبتمبر', 'أكتوبر', 'نوفمبر', 'ديسمبر']

# «الصيانة الوقائية»: what a car needs and how often — every N km or N months, whichever comes first (0 = no km limit).
MAINTENANCE_PLAN = [
    ('oil', 'تغيير الزيت والفلتر', 'fa-oil-can', 5000, 6),
    ('air_filter', 'فلتر الهوا', 'fa-wind', 10000, 12),
    ('tires', 'ترصيص وتبديل الكاوتش', 'fa-circle-notch', 10000, 6),
    ('brakes', 'فحص الفرامل والتيل', 'fa-compact-disc', 20000, 12),
    ('spark', 'البوجيهات', 'fa-bolt', 30000, 24),
    ('coolant', 'مياه الرادياتير', 'fa-thermometer-half', 40000, 24),
    ('battery', 'فحص البطارية', 'fa-car-battery', 0, 12),
    ('ac', 'صيانة التكييف', 'fa-snowflake', 0, 12),
]
PLAN = {key: {'key': key, 'name': name, 'icon': icon, 'km': km, 'months': months} for key, name, icon, km, months in MAINTENANCE_PLAN}
SOON_KM = 1000      # «قرّب ميعادها» when 1000 km or 30 days are left
SOON_DAYS = 30

# Dashboard warning lights (name, icon, level, meaning, what to do). red = stop now, amber = check soon, green = info.
WARNING_LIGHTS = [
    ('ضغط الزيت', 'fa-oil-can', 'red', 'ضغط الزيت في الموتور قليل.', 'اركن فورًا واطفي الموتور، وبص على مستوى الزيت. ما تكمّلش سواقة.'),
    ('حرارة الموتور', 'fa-thermometer-full', 'red', 'الموتور سخن زيادة عن اللزوم.', 'اركن واطفي التكييف، وما تفتحش غطا الرادياتير وهو سخن.'),
    ('الفرامل', 'fa-exclamation-circle', 'red', 'فرامل اليد مشدودة أو زيت الفرامل ناقص.', 'نزّل فرامل اليد، ولو فضلت منورة روح أقرب مركز حالًا.'),
    ('الشحن والبطارية', 'fa-car-battery', 'red', 'الدينامو مش بيشحن البطارية.', 'اطفي الأجهزة الكهربا وروح أقرب مركز قبل ما البطارية تفضى.'),
    ('فحص الموتور', 'fa-tools', 'amber', 'حساس أو جزء في الموتور فيه مشكلة.', 'لو ثابتة اعمل فحص كمبيوتر قريب، ولو بتنور وتطفي هدّي السرعة واعمل فحص فورًا.'),
    ('ABS', 'fa-ban', 'amber', 'نظام منع انغلاق الفرامل مش شغال.', 'الفرامل العادية شغالة، بس سوق براحة واعمل فحص.'),
    ('ضغط الكاوتش', 'fa-circle-notch', 'amber', 'كاوتش ضغطه قليل.', 'قيس الضغط في أقرب بنزينة ونفخه حسب كتالوج العربية.'),
    ('الوسادة الهوائية', 'fa-user-shield', 'amber', 'نظام الإيرباج فيه عطل.', 'اعمل فحص في أقرب فرصة، لأن الإيرباج ممكن ما يفتحش في حادثة.'),
    ('البنزين', 'fa-gas-pump', 'amber', 'البنزين قرّب يخلص.', 'موّن في أقرب بنزينة، والسواقة على الاحتياطي بتتعب طرمبة البنزين.'),
    ('النور العالي', 'fa-lightbulb', 'green', 'النور العالي شغال.', 'وطّيه لما تقابل عربية جاية عشان ما تعميش السواق.'),
]

# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

SCHEMA = '''
-- «المستخدم» (id, name, phone, email, password) and «الأدمن» (email, password) in one table with a role.
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    phone TEXT NOT NULL DEFAULT '',
    area TEXT,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'user',          -- user / admin
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

-- Service sections («أقسام»): mechanics, electrics, body & paint… for centers; batteries, tyres… for parts shops.
CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,                          -- service / parts
    name TEXT NOT NULL,
    icon TEXT NOT NULL DEFAULT 'fa-wrench',
    description TEXT,
    UNIQUE (kind, name)
);

-- «مراكز الصيانة» (D2) and «مراكز بيع قطع الغيار» (D3): id, name, description, address + services and hours.
CREATE TABLE IF NOT EXISTS centers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,                          -- service / parts
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    area TEXT NOT NULL,
    address TEXT NOT NULL,
    phone TEXT NOT NULL,
    whatsapp TEXT,
    open_time TEXT NOT NULL DEFAULT '09:00',     -- HH:MM
    close_time TEXT NOT NULL DEFAULT '21:00',    -- HH:MM (earlier than open_time = closes after midnight)
    closed_day INTEGER NOT NULL DEFAULT -1,      -- 0 Monday … 6 Sunday, -1 open every day
    brands TEXT NOT NULL DEFAULT 'كل الماركات',   -- comma separated
    services TEXT,                               -- one per line: «الخدمة | السعر من»
    price_level INTEGER NOT NULL DEFAULT 2,
    certified INTEGER NOT NULL DEFAULT 0,        -- «معتمد» badge
    image TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    added_by INTEGER REFERENCES users(id) ON DELETE SET NULL,     -- «يضيف»: the admin who added it
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS center_categories (
    center_id INTEGER NOT NULL REFERENCES centers(id) ON DELETE CASCADE,
    category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
    PRIMARY KEY (center_id, category_id)
);

-- One rating and comment per user per center.
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    center_id INTEGER NOT NULL REFERENCES centers(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
    comment TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (center_id, user_id)
);

-- «يبحث عن»: the centers a user saved.
CREATE TABLE IF NOT EXISTS favorites (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    center_id INTEGER NOT NULL REFERENCES centers(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, center_id)
);

-- DFD processes 2 and 3: a user asks for a center to be added, the admin adds it (or not) and confirms.
CREATE TABLE IF NOT EXISTS requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    area TEXT NOT NULL,
    address TEXT,
    phone TEXT,
    note TEXT,
    status TEXT NOT NULL DEFAULT 'pending',      -- pending / added / rejected
    admin_note TEXT,
    center_id INTEGER REFERENCES centers(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
);

-- Awareness content («التوعية»).
CREATE TABLE IF NOT EXISTS tips (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    topic TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    body TEXT NOT NULL,
    icon TEXT NOT NULL DEFAULT 'fa-lightbulb',
    minutes INTEGER NOT NULL DEFAULT 2,
    created_at TEXT NOT NULL
);

-- «جراجي»: the user's cars and the services done on them.
CREATE TABLE IF NOT EXISTS cars (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    brand TEXT NOT NULL,
    model TEXT NOT NULL,
    year INTEGER NOT NULL,
    plate TEXT,
    km INTEGER NOT NULL DEFAULT 0,               -- current odometer reading
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS services_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    car_id INTEGER NOT NULL REFERENCES cars(id) ON DELETE CASCADE,
    service TEXT NOT NULL,                       -- a MAINTENANCE_PLAN key
    day TEXT NOT NULL,                           -- YYYY-MM-DD
    km INTEGER NOT NULL,
    cost INTEGER,
    center_id INTEGER REFERENCES centers(id) ON DELETE SET NULL,
    note TEXT,
    created_at TEXT NOT NULL
);

-- «تقييم النظام وترك التعليقات».
CREATE TABLE IF NOT EXISTS feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    name TEXT NOT NULL,
    rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    text TEXT NOT NULL,
    link TEXT,
    icon TEXT NOT NULL DEFAULT 'fa-bell',
    is_read INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
'''

SAMPLE_CATEGORIES = [
    ('service', 'ميكانيكا', 'fa-cogs', 'موتور وفتيس وعفشة وفرامل.'),
    ('service', 'كهرباء سيارات', 'fa-bolt', 'دينامو ومارش وضفاير وإضاءة.'),
    ('service', 'سمكرة ودهان', 'fa-spray-can', 'تصليح الخبطات والدهان الفرن.'),
    ('service', 'تكييف', 'fa-snowflake', 'شحن فريون وصيانة الكمبروسر.'),
    ('service', 'كاوتش وترصيص', 'fa-circle-notch', 'ترصيص وزوايا وتغيير كاوتش.'),
    ('service', 'زيوت وفلاتر', 'fa-oil-can', 'تغيير زيت وفلاتر في نص ساعة.'),
    ('service', 'غسيل وتلميع', 'fa-soap', 'غسيل وتلميع ونانو سيراميك.'),
    ('service', 'فحص كمبيوتر', 'fa-laptop-medical', 'فحص شامل قبل الشراء وقراءة الأعطال.'),
    ('parts', 'قطع ميكانيكا', 'fa-cogs', 'تيل وفلاتر وطرمبات وقطع عفشة.'),
    ('parts', 'بطاريات وكهرباء', 'fa-car-battery', 'بطاريات ولمبات وحساسات.'),
    ('parts', 'كاوتش وجنوط', 'fa-circle-notch', 'كاوتش بكل المقاسات وجنوط.'),
    ('parts', 'زيوت وإضافات', 'fa-oil-can', 'زيوت موتور وفتيس ومياه رادياتير.'),
    ('parts', 'إكسسوارات', 'fa-car', 'شاشات وفرش وكاميرات خلفية.'),
]
SAMPLE_USERS = [
    ('أحمد سمير', 'ahmed@car.com', '01001234567', 'مدينة نصر'),
    ('منى حسن', 'mona@car.com', '01112345678', 'المعادي'),
    ('كريم عادل', 'karim@car.com', '01223456789', 'الشيخ زايد'),
]
# kind, name, description, area, address, phone, whatsapp, open, close, closed day, brands, services, price level, certified, categories
SAMPLE_CENTERS = [
    ('service', 'مركز الأمان لصيانة السيارات', 'مركز متكامل للميكانيكا والكهرباء والفحص بالكمبيوتر، بفريق مهندسين وضمان على الشغل 3 شهور.',
     'مدينة نصر', '15 شارع مكرم عبيد، المنطقة السادسة', '01011122233', '01011122233', '09:00', '22:00', 4, ALL_BRANDS,
     'فحص كمبيوتر شامل | 300\nتغيير زيت وفلتر | 450\nتغيير تيل فرامل | 350\nصيانة 10 آلاف كيلو | 1200', 2, 1,
     ['ميكانيكا', 'كهرباء سيارات', 'فحص كمبيوتر', 'زيوت وفلاتر']),
    ('service', 'أوتو كلينك المعادي', 'متخصصين في العربيات الكوري والياباني: ميكانيكا وعفشة وتكييف.', 'المعادي', 'شارع 9، بجوار محطة المترو',
     '01122233344', '01122233344', '10:00', '20:00', 6, 'هيونداي, كيا, تويوتا, نيسان, ميتسوبيشي',
     'صيانة تكييف وشحن فريون | 600\nتغيير مساعدين (الجوز) | 900\nضبط زوايا | 250', 2, 1, ['ميكانيكا', 'تكييف', 'كاوتش وترصيص']),
    ('service', 'ورشة الأسطى رمضان للسمكرة والدهان', 'سمكرة ودهان فرن بألوان أصلية ومطابقة كمبيوتر للون.', 'حلوان', 'المنطقة الصناعية، شارع المصانع',
     '01233344455', None, '08:00', '18:00', 4, ALL_BRANDS, 'دهان رفرف | 1500\nتصليح خبطة باب | 1200\nتلميع كامل | 800', 1, 0,
     ['سمكرة ودهان', 'غسيل وتلميع']),
    ('service', 'كويك لوب', 'تغيير زيت وفلاتر وأنت مستني في 30 دقيقة، وفحص 20 نقطة ببلاش.', 'التجمع الخامس', 'التسعين الشمالي، مول الياسمين',
     '01544455566', '01544455566', '08:00', '00:00', -1, ALL_BRANDS, 'تغيير زيت وفلتر | 400\nفلتر هوا | 150\nفحص 20 نقطة | 0', 2, 1,
     ['زيوت وفلاتر', 'كاوتش وترصيص']),
    ('service', 'سبيد كار سيرفيس', 'كهرباء سيارات وبرمجة مفاتيح وتركيب إكسسوارات.', 'الشيخ زايد', 'الحي الثاني، سنتر الأمل',
     '01055566677', '01055566677', '11:00', '23:00', -1, ALL_BRANDS, 'كشف كهرباء | 200\nبرمجة مفتاح | 750\nتركيب كاميرا خلفية | 400', 2, 0,
     ['كهرباء سيارات', 'فحص كمبيوتر']),
    ('service', 'مركز النجمة - مرسيدس وبي إم', 'مركز متخصص في العربيات الألماني بقطع أصلية وأجهزة فحص الوكالة.', 'مصر الجديدة', 'شارع الحجاز، ميدان المحكمة',
     '01266677788', None, '09:00', '19:00', 4, 'مرسيدس, بي إم دبليو', 'فحص كمبيوتر وكالة | 600\nصيانة دورية | 3500\nتغيير زيت فتيس | 1800', 3, 1,
     ['ميكانيكا', 'كهرباء سيارات', 'فحص كمبيوتر']),
    ('service', 'كار سبا للغسيل والتلميع', 'غسيل يدوي وتنظيف داخلي بالبخار ونانو سيراميك.', 'المهندسين', 'شارع شهاب',
     '01177788899', '01177788899', '10:00', '22:00', -1, ALL_BRANDS, 'غسيل خارجي وداخلي | 150\nتنظيف فرش بالبخار | 500\nنانو سيراميك | 4500', 2, 0,
     ['غسيل وتلميع']),
    ('service', 'مركز الإسكندرية لصيانة السيارات', 'ميكانيكا وكهرباء وتكييف، وخدمة سحب العربية لحد المركز.', 'الإسكندرية', 'سموحة، شارع فوزي معاذ',
     '01288899900', '01288899900', '09:00', '21:00', 4, 'شيفروليه, رينو, بيجو, فيات, سكودا', 'صيانة 20 ألف كيلو | 1500\nشحن فريون | 450\nونش داخل إسكندرية | 350', 1, 1,
     ['ميكانيكا', 'تكييف', 'كهرباء سيارات']),
    ('parts', 'الحرمين لقطع غيار السيارات', 'قطع غيار أصلية وبديلة للعربيات الكوري والياباني بضمان.', 'مدينة نصر', 'شارع عباس العقاد',
     '01099988877', '01099988877', '10:00', '22:00', 4, 'هيونداي, كيا, تويوتا, نيسان', 'تيل فرامل أصلي | 650\nفلتر زيت | 120\nطرمبة بنزين | 1800', 2, 1,
     ['قطع ميكانيكا', 'زيوت وإضافات']),
    ('parts', 'باور للبطاريات', 'بطاريات بكل الأحجام مع تركيب وفحص مجاني للدينامو.', 'الدقي', 'شارع التحرير',
     '01188877766', '01188877766', '09:00', '23:00', -1, ALL_BRANDS, 'بطارية 60 أمبير | 2800\nبطارية 70 أمبير | 3400\nفحص دينامو | 0', 2, 1,
     ['بطاريات وكهرباء']),
    ('parts', 'عالم الكاوتش', 'كاوتش وجنوط بكل المقاسات وترصيص مجاني مع الشراء.', '6 أكتوبر', 'المحور المركزي، الحي المتميز',
     '01277766655', None, '09:00', '21:00', 6, ALL_BRANDS, 'كاوتش 14 بوصة | 2200\nكاوتش 16 بوصة | 3100\nجنط سبور 16 | 4500', 1, 0,
     ['كاوتش وجنوط']),
    ('parts', 'أوتو أكسسوار', 'شاشات أندرويد وكاميرات وحساسات ركن وفرش جلد.', 'المعادي', 'شارع النصر، المعادي الجديدة',
     '01566655544', '01566655544', '12:00', '23:00', -1, ALL_BRANDS, 'شاشة أندرويد 9 بوصة | 3500\nحساسات ركن | 900\nفرش جلد | 4000', 2, 0,
     ['إكسسوارات', 'بطاريات وكهرباء']),
]
# center index, user index, rating, comment
SAMPLE_REVIEWS = [
    (0, 0, 5, 'شغل محترم جدًا والفاتورة واضحة، والمهندس شرحلي كل حاجة قبل ما يبدأ.'),
    (0, 1, 4, 'كويسين بس الزحمة يوم الخميس كبيرة، احجز بدري.'),
    (1, 1, 5, 'صلّحوا التكييف من أول مرة وبسعر معقول.'),
    (3, 0, 4, 'سريعين فعلًا، غيّرت الزيت في 25 دقيقة.'),
    (3, 2, 5, 'فحص الـ 20 نقطة لقى مشكلة في التيل قبل ما تكبر. شكرًا!'),
    (5, 2, 5, 'أحسن من الوكالة وأرخص.'),
    (8, 0, 4, 'القطع أصلية والأسعار كويسة.'),
    (9, 1, 5, 'غيّروا البطارية عندي في البيت في نص ساعة.'),
    (4, 2, 3, 'الشغل كويس بس الميعاد اتأخر شوية.'),
]
SAMPLE_TIPS = [
    ('periodic', 'إمتى تغيّر زيت عربيتك؟', 'الزيت هو دم الموتور. اعرف ميعاده الصح عشان ما تخسرش الموتور.',
     'أغلب العربيات محتاجة تغيير زيت كل 5000 لـ 10000 كيلو حسب نوع الزيت، أو كل 6 شهور لو مش بتمشي كتير.\n'
     'الزيت المعدني بيستحمل أقل، والتخليقي (Fully Synthetic) بيستحمل أكتر.\n'
     'غيّر فلتر الزيت مع كل تغيير زيت، وبص على مستوى الزيت بنفسك مرة كل أسبوعين والموتور بارد.\n'
     'لو لون الزيت بقى أسود جدًا أو تقيل، أو لمبة الزيت نوّرت، ما تستناش الميعاد.', 'fa-oil-can', 3),
    ('safety', 'افحص الكاوتش في دقيقتين', 'ضغط الكاوتش الصح بيوفّر بنزين وبيحميك من الانفجار على الطريق.',
     'ضغط الكاوتش مكتوب على ستيكر جنب باب السواق أو في كتالوج العربية.\n'
     'قيس الضغط والكاوتش بارد، مرة كل أسبوعين وقبل أي سفر.\n'
     'شوف عمق المداس: لو أقل من 1.6 مم لازم تغيّر.\n'
     'الكاوتش اللي عدّى 5 سنين من تاريخ الإنتاج خطر حتى لو شكله كويس.', 'fa-circle-notch', 2),
    ('save', 'الصيانة الوقائية أرخص من التصليح', 'تغيير تيل الفرامل بـ 350 جنيه أحسن من تغيير الطنابير بـ 2000.',
     'كل عطل كبير بيبدأ بعلامة صغيرة: صوت، ريحة، أو لمبة على التابلوه.\n'
     'امشي على جدول صيانة واضح وسجّل كل حاجة بتعملها في «جراجي».\n'
     'روح لمركز معتمد واطلب فاتورة فيها القطع اللي اتغيرت.\n'
     'قارن بين أكتر من مركز وشوف تقييمات الناس قبل ما تقرر.', 'fa-piggy-bank', 3),
    ('seasons', 'جهّز عربيتك للصيف', 'الحر أكبر عدو للموتور والبطارية والتكييف.',
     'افحص مياه الرادياتير ومستواها، واتأكد إن مروحة الرادياتير شغالة.\n'
     'اعمل صيانة للتكييف قبل الصيف: شحن فريون وتنظيف الفلتر.\n'
     'البطارية بتتعب في الحر، افحصها لو عدّى عليها سنتين.\n'
     'ما تسيبش العربية في الشمس فترات طويلة، واستخدم شمسية للزجاج.', 'fa-sun', 2),
    ('seasons', 'السواقة في الشتا والمطر', 'المساحات والنور والفرامل أهم 3 حاجات في الشتا.',
     'غيّر المساحات لو بتسيب خطوط على الزجاج.\n'
     'اتأكد إن كل الأنوار شغالة، خصوصًا الفوانيس والفرامل.\n'
     'سيب مسافة أكبر بينك وبين اللي قدامك، لأن الفرامل بتاخد مسافة أطول على الأرض المبلولة.\n'
     'لو العربية زحلقت ما تدوسش فرامل جامد، وخفف البنزين ووجّه الدركسيون ناحية الطريق.', 'fa-snowflake', 2),
    ('safety', 'شنطة الطوارئ في عربيتك', 'حاجات بسيطة ممكن تنقذك لو العربية عطلت على الطريق.',
     'استبن منفوخ وكوريك ومفتاح عجل.\n'
     'كابلات اشتراك للبطارية ومثلث عاكس.\n'
     'طفاية حريق صغيرة وشنطة إسعافات أولية.\n'
     'كشاف ومياه ورقم ونش موثوق متسجل على موبايلك.', 'fa-car-crash', 2),
]
# user index, brand, model, year, plate, km, [(service, days ago, km at service, cost, center index or None)]
SAMPLE_CARS = [
    (0, 'هيونداي', 'إلنترا', 2019, 'س ط ر 1234', 58200, [('oil', 150, 54000, 450, 0), ('air_filter', 300, 49000, 150, 0),
                                                         ('brakes', 200, 52000, 350, 0), ('tires', 400, 45000, 250, 1), ('battery', 420, 44000, None, None)]),
    (1, 'كيا', 'سيراتو', 2021, 'م ن ع 5678', 31500, [('oil', 60, 29000, 400, 3), ('ac', 330, 22000, 600, 1)]),
    (2, 'تويوتا', 'كورولا', 2017, 'ك ر م 9012', 112000, [('oil', 40, 110500, 400, 3)]),
]
# user index, kind, name, area, address, phone, note, status
SAMPLE_REQUESTS = [
    (0, 'service', 'ورشة الحاج سيد للعفشة', 'مدينة نصر', 'شارع الطيران', '01019191919', 'أسطى شاطر جدًا في العفشة وأسعاره معقولة.', 'pending'),
    (2, 'parts', 'الشروق لقطع الغيار', 'الشيخ زايد', 'السوق التجاري', '01229292929', 'عنده قطع العربيات الصيني.', 'pending'),
]


def get_db():
    """One connection per request, closed at the end of the request."""
    if 'db' not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
        g.db.execute('PRAGMA foreign_keys = ON')
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop('db', None)
    if db is not None:
        db.close()


def query(sql, args=(), one=False):
    rows = get_db().execute(sql, args).fetchall()
    if one:
        return rows[0] if rows else None
    return rows


def execute(sql, args=()):
    db = get_db()
    cursor = db.execute(sql, args)
    db.commit()
    return cursor


def count(sql, args=()):
    return get_db().execute(sql, args).fetchone()[0]


def now_text():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def today_text():
    return date.today().isoformat()


def init_db():
    """Create the tables and the admin account. On the very first run also add sample content."""
    first_run = not os.path.exists(DATABASE)
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    db = sqlite3.connect(DATABASE)
    db.execute('PRAGMA foreign_keys = ON')
    db.executescript(SCHEMA)
    if not db.execute('SELECT 1 FROM users WHERE email = ?', (ADMIN_EMAIL,)).fetchone():
        db.execute("INSERT INTO users (name, email, password_hash, role, created_at) VALUES (?, ?, ?, 'admin', ?)",
                   ('إدارة النظام', ADMIN_EMAIL, generate_password_hash(ADMIN_PASSWORD), now_text()))
    if first_run:
        seed_samples(db)
    db.commit()
    db.close()


def seed_samples(db):
    """Sample sections, centers, users (password 12345), reviews, tips, cars and requests."""
    stamp = now_text()
    password = generate_password_hash('12345')
    admin_id = db.execute('SELECT id FROM users WHERE email = ?', (ADMIN_EMAIL,)).fetchone()[0]
    categories = {}
    for kind, name, icon, text in SAMPLE_CATEGORIES:
        categories[(kind, name)] = db.execute('INSERT INTO categories (kind, name, icon, description) VALUES (?, ?, ?, ?)',
                                              (kind, name, icon, text)).lastrowid
    users = [db.execute('INSERT INTO users (name, email, phone, area, password_hash, created_at) VALUES (?, ?, ?, ?, ?, ?)',
                        (name, email, phone, area, password, stamp)).lastrowid for name, email, phone, area in SAMPLE_USERS]
    centers = []
    for (kind, name, text, area, address, phone, whatsapp, opens, closes, closed, brands, services, price, certified,
         cats) in SAMPLE_CENTERS:
        center_id = db.execute('''INSERT INTO centers (kind, name, description, area, address, phone, whatsapp, open_time, close_time,
                                  closed_day, brands, services, price_level, certified, added_by, created_at)
                                  VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                               (kind, name, text, area, address, phone, whatsapp, opens, closes, closed, brands, services, price,
                                certified, admin_id, stamp)).lastrowid
        for cat in cats:
            db.execute('INSERT INTO center_categories (center_id, category_id) VALUES (?, ?)', (center_id, categories[(kind, cat)]))
        centers.append(center_id)
    for ci, ui, rating, comment in SAMPLE_REVIEWS:
        db.execute('INSERT INTO reviews (center_id, user_id, rating, comment, created_at) VALUES (?, ?, ?, ?, ?)',
                   (centers[ci], users[ui], rating, comment, stamp))
    db.execute('INSERT INTO favorites (user_id, center_id, created_at) VALUES (?, ?, ?)', (users[0], centers[0], stamp))
    db.execute('INSERT INTO favorites (user_id, center_id, created_at) VALUES (?, ?, ?)', (users[0], centers[8], stamp))
    for topic, title, summary, body, icon, minutes in SAMPLE_TIPS:
        db.execute('INSERT INTO tips (topic, title, summary, body, icon, minutes, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)',
                   (topic, title, summary, body, icon, minutes, stamp))
    for ui, brand, model, year, plate, km, logs in SAMPLE_CARS:
        car_id = db.execute('INSERT INTO cars (user_id, brand, model, year, plate, km, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)',
                            (users[ui], brand, model, year, plate, km, stamp)).lastrowid
        for service, days_ago, at_km, cost, ci in logs:
            db.execute('INSERT INTO services_log (car_id, service, day, km, cost, center_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)',
                       (car_id, service, (date.today() - timedelta(days=days_ago)).isoformat(), at_km, cost,
                        centers[ci] if ci is not None else None, stamp))
    for ui, kind, name, area, address, phone, note, status in SAMPLE_REQUESTS:
        db.execute('''INSERT INTO requests (user_id, kind, name, area, address, phone, note, status, created_at)
                      VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''', (users[ui], kind, name, area, address, phone, note, status, stamp))
    db.execute('INSERT INTO feedback (user_id, name, rating, text, created_at) VALUES (?, ?, 5, ?, ?)',
               (users[1], 'منى حسن', 'فكرة جدول الصيانة في جراجي فادتني جدًا، بقيت عارفة كل حاجة ميعادها إمتى.', stamp))


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def form_values(*keys):
    return {key: request.form.get(key, '').strip() for key in keys}


def flash_errors(errors):
    for message in errors:
        flash(message, 'error')


def save_image(file):
    """Save an uploaded photo in static/uploads. Returns (filename, error)."""
    if not file or not file.filename:
        return None, None
    extension = file.filename.rsplit('.', 1)[-1].lower() if '.' in file.filename else ''
    if extension not in IMAGE_TYPES:
        return None, 'الصورة لازم تكون PNG أو JPG أو WEBP أو GIF.'
    filename = f'{uuid.uuid4().hex}.{extension}'
    file.save(os.path.join(UPLOAD_DIR, filename))
    return filename, None


def delete_image(filename):
    if filename:
        path = os.path.join(UPLOAD_DIR, os.path.basename(filename))
        if os.path.isfile(path):
            os.remove(path)


def parse_day(text):
    try:
        return datetime.strptime((text or '')[:10], '%Y-%m-%d').date()
    except ValueError:
        return None


def valid_clock(text):
    return bool(re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', text or ''))


def valid_phone(text):
    return bool(re.fullmatch(r'01[0125]\d{8}', text or ''))


def add_months(day, months):
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    return date(year, month, min(day.day, 28 if month == 2 else 30 if month in (4, 6, 9, 11) else 31))


def notify(user_id, text, link=None, icon='fa-bell'):
    execute('INSERT INTO notifications (user_id, text, link, icon, created_at) VALUES (?, ?, ?, ?, ?)',
            (user_id, text, link, icon, now_text()))


def notify_admins(text, link, icon='fa-inbox'):
    for admin in query("SELECT id FROM users WHERE role = 'admin'"):
        notify(admin['id'], text, link, icon)


def safe_back(default):
    back = request.form.get('back', '')
    return back if back.startswith('/') and not back.startswith('//') else default


def open_state(center, moment=None):
    """Is the center open right now? Returns (is_open, short text)."""
    moment = moment or datetime.now()
    opens, closes = center['open_time'], center['close_time']
    clock = moment.strftime('%H:%M')
    overnight = closes <= opens               # e.g. 08:00 → 00:00 closes after midnight
    weekday = moment.weekday()
    if overnight and clock < closes:          # still yesterday's working hours
        weekday = (weekday - 1) % 7
    if weekday == center['closed_day']:
        return False, f'أجازة يوم {WEEKDAYS[center["closed_day"]]}'
    is_open = (opens <= clock or clock < closes) if overnight else (opens <= clock < closes)
    if is_open:
        return True, f'مفتوح لحد {nice_clock(closes)}'
    return False, f'بيفتح {nice_clock(opens)}'


# ---------------------------------------------------------------------------
# «جراجي»: what each car needs next
# ---------------------------------------------------------------------------

def car_schedule(car):
    """For every item of the maintenance plan: when it was last done, when it is due and how urgent it is."""
    last = {row['service']: row for row in query(
        '''SELECT l.* FROM services_log l WHERE l.car_id = ? AND l.id = (SELECT l2.id FROM services_log l2
           WHERE l2.car_id = l.car_id AND l2.service = l.service ORDER BY l2.day DESC, l2.km DESC, l2.id DESC LIMIT 1)''', (car['id'],))}
    today = date.today()
    items = []
    for key, name, icon, km_every, months in MAINTENANCE_PLAN:
        item = {'key': key, 'name': name, 'icon': icon, 'km_every': km_every, 'months': months, 'last': last.get(key)}
        if item['last'] is None:
            item.update(state='unknown', used=0, text='ما اتسجلتش لسه')
        else:
            done_day = parse_day(item['last']['day'])
            due_day = add_months(done_day, months)
            days_left = (due_day - today).days
            used = (today - done_day).days / max((due_day - done_day).days, 1)
            item.update(due_day=due_day.isoformat(), days_left=days_left)
            km_left = None
            if km_every:
                km_left = item['last']['km'] + km_every - car['km']
                item['due_km'] = item['last']['km'] + km_every
                used = max(used, (car['km'] - item['last']['km']) / km_every)
            item['km_left'] = km_left
            if days_left <= 0 or (km_left is not None and km_left <= 0):
                item.update(state='overdue', text='ميعادها فات')
            elif days_left <= SOON_DAYS or (km_left is not None and km_left <= SOON_KM):
                item.update(state='soon', text='قرّب ميعادها')
            else:
                item.update(state='ok', text='تمام')
            item['used'] = min(max(used, 0), 1)
        items.append(item)
    order = {'overdue': 0, 'soon': 1, 'unknown': 2, 'ok': 3}
    return sorted(items, key=lambda i: order[i['state']])


def car_health(schedule):
    """A 0-100 score for the gauge: full marks for items done on time, less for soon / unknown / overdue."""
    points = {'ok': 1, 'soon': 0.6, 'unknown': 0.4, 'overdue': 0}
    return round(sum(points[item['state']] for item in schedule) / len(schedule) * 100)


def due_count(user_id):
    return sum(1 for car in query('SELECT * FROM cars WHERE user_id = ?', (user_id,))
               for item in car_schedule(car) if item['state'] in ('overdue', 'soon'))


# ---------------------------------------------------------------------------
# Login, roles and CSRF
# ---------------------------------------------------------------------------

def current_user():
    if 'user' not in g:
        user_id = session.get('user_id')
        g.user = query('SELECT * FROM users WHERE id = ?', (user_id,), one=True) if user_id else None
        if g.user is not None and not g.user['is_active']:
            session.clear()
            g.user = None
    return g.user


def role_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            me = current_user()
            if me is None:
                flash('سجّل دخولك الأول عشان تكمّل.', 'error')
                return redirect(url_for('login', next=request.path))
            if roles and me['role'] not in roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


login_required = role_required()
user_required = role_required('user')
admin_required = role_required('admin')


def csrf_token():
    if 'csrf_token' not in session:
        session['csrf_token'] = secrets.token_hex(16)
    return session['csrf_token']


app.jinja_env.globals['csrf_token'] = csrf_token
app.jinja_env.globals['open_state'] = open_state
app.jinja_env.globals['clean'] = lambda values, **changes: {k: v for k, v in {**values, **changes}.items() if v}


@app.before_request
def check_csrf():
    if request.method == 'POST':
        token = session.get('csrf_token')
        if not token or request.form.get('csrf_token') != token:
            abort(400)


# ---------------------------------------------------------------------------
# Template filters and values
# ---------------------------------------------------------------------------

@app.template_filter('full_date')
def full_date(value):
    day = parse_day(value)
    return f'{day.day} {ARABIC_MONTHS[day.month - 1]} {day.year}' if day else ''


@app.template_filter('nice_clock')
def nice_clock(value):
    try:
        moment = datetime.strptime(value or '', '%H:%M')
    except ValueError:
        return value or ''
    if moment.hour == 0 and moment.minute == 0:
        return '12 بالليل'
    return f'{(moment.hour - 1) % 12 + 1}:{moment.minute:02d} {"ص" if moment.hour < 12 else "م"}'


@app.template_filter('time_ago')
def time_ago(value):
    try:
        moment = datetime.strptime((value or '')[:19], '%Y-%m-%d %H:%M:%S')
    except ValueError:
        return ''
    seconds = (datetime.now() - moment).total_seconds()
    if seconds < 60:
        return 'دلوقتي'
    if seconds < 3600:
        return f'من {int(seconds // 60)} دقيقة'
    if seconds < 86400:
        return f'من {int(seconds // 3600)} ساعة'
    return full_date(value)


@app.template_filter('initials')
def initials(name):
    words = (name or '').split()
    return ''.join(word[0] for word in words[:2]) or '؟'


@app.template_filter('first_name')
def first_name(name):
    words = (name or '').split()
    return words[0] if words else ''


@app.template_filter('lines')
def lines(text):
    return [line.strip() for line in (text or '').splitlines() if line.strip()]


@app.template_filter('services')
def services_filter(text):
    """«تغيير زيت | 450» → [('تغيير زيت', 450)]; the price is optional."""
    result = []
    for line in lines(text):
        name, _, price = line.partition('|')
        digits = re.sub(r'\D', '', price)
        result.append((name.strip(), int(digits) if digits else None))
    return result


@app.template_filter('brand_list')
def brand_list(text):
    return [b.strip() for b in (text or '').split(',') if b.strip()]


@app.template_filter('num')
def num(value):
    return f'{int(value or 0):,}'.replace(',', '٬')


@app.template_filter('money')
def money(value):
    return f'{num(value)} ج.م'


@app.template_filter('maps')
def maps_link(center):
    return 'https://www.google.com/maps/search/?api=1&query=' + quote(f'{center["name"]} {center["address"]} {center["area"]}')


@app.template_filter('whatsapp')
def whatsapp_link(phone):
    return 'https://wa.me/2' + re.sub(r'\D', '', phone or '')


@app.context_processor
def template_values():
    me = current_user()
    unread = count('SELECT COUNT(*) FROM notifications WHERE user_id = ? AND is_read = 0', (me['id'],)) if me else 0
    badges = {}
    if me and me['role'] == 'admin':
        badges = {'requests': count("SELECT COUNT(*) FROM requests WHERE status = 'pending'")}
    elif me:
        badges = {'due': due_count(me['id'])}
    return {'current_user': me, 'SITE': SITE, 'KINDS': KINDS, 'KIND_ICONS': KIND_ICONS, 'AREAS': AREAS, 'BRANDS': BRANDS,
            'ALL_BRANDS': ALL_BRANDS, 'WEEKDAYS': WEEKDAYS, 'PRICE_LEVELS': PRICE_LEVELS, 'REQUEST_STATUSES': REQUEST_STATUSES,
            'SORTS': SORTS, 'TIP_TOPICS': TIP_TOPICS, 'PLAN': PLAN, 'MAINTENANCE_PLAN': MAINTENANCE_PLAN,
            'CATEGORY_ICONS': CATEGORY_ICONS, 'TIP_ICONS': TIP_ICONS, 'unread': unread, 'badges': badges,
            'today': today_text(), 'year_now': date.today().year}


# Centers with their rating and number of reviews.
CENTERS_SQL = '''SELECT c.*, (SELECT ROUND(AVG(r.rating), 1) FROM reviews r WHERE r.center_id = c.id) AS rating,
                        (SELECT COUNT(*) FROM reviews r WHERE r.center_id = c.id) AS reviews_count
                 FROM centers c'''


def center_categories(center_ids):
    """{center id: [category rows]} for a list of centers, in one query."""
    result = {cid: [] for cid in center_ids}
    if center_ids:
        marks = ','.join('?' * len(center_ids))
        for row in query(f'''SELECT cc.center_id, k.* FROM center_categories cc JOIN categories k ON k.id = cc.category_id
                             WHERE cc.center_id IN ({marks}) ORDER BY k.id''', center_ids):
            result[row['center_id']].append(row)
    return result


def favorite_ids(user):
    if not user or user['role'] != 'user':
        return set()
    return {row['center_id'] for row in query('SELECT center_id FROM favorites WHERE user_id = ?', (user['id'],))}


# ---------------------------------------------------------------------------
# Public pages: home, centers, center details, awareness, about
# ---------------------------------------------------------------------------

@app.route('/')
def index():
    me = current_user()
    top = query(CENTERS_SQL + ' WHERE c.is_active = 1 ORDER BY rating IS NULL, rating DESC, reviews_count DESC LIMIT 6')
    open_now = sum(1 for c in query('SELECT * FROM centers WHERE is_active = 1') if open_state(c)[0])
    categories = query('''SELECT k.*, (SELECT COUNT(*) FROM center_categories cc JOIN centers c ON c.id = cc.center_id
                          WHERE cc.category_id = k.id AND c.is_active = 1) AS n FROM categories k ORDER BY k.kind DESC, k.id''')
    stats = {'centers': count("SELECT COUNT(*) FROM centers WHERE is_active = 1 AND kind = 'service'"),
             'parts': count("SELECT COUNT(*) FROM centers WHERE is_active = 1 AND kind = 'parts'"),
             'areas': count('SELECT COUNT(DISTINCT area) FROM centers WHERE is_active = 1'),
             'reviews': count('SELECT COUNT(*) FROM reviews'), 'open': open_now}
    garage = None
    if me and me['role'] == 'user':
        car = query('SELECT * FROM cars WHERE user_id = ? ORDER BY id LIMIT 1', (me['id'],), one=True)
        if car:
            schedule = car_schedule(car)
            garage = {'car': car, 'due': [i for i in schedule if i['state'] in ('overdue', 'soon')], 'health': car_health(schedule)}
    return render_template('index/index.html', top=top, cats=center_categories([c['id'] for c in top]), categories=categories,
                           stats=stats, tips=query('SELECT * FROM tips ORDER BY id DESC LIMIT 3'), garage=garage,
                           favs=favorite_ids(me), lights=WARNING_LIGHTS[:5])


@app.route('/centers')
def centers():
    me = current_user()
    f = {key: request.args.get(key, '').strip() for key in ('q', 'kind', 'cat', 'area', 'brand', 'open', 'sort')}
    sql, args = CENTERS_SQL + ' WHERE c.is_active = 1', []
    if f['kind'] in KINDS:
        sql += ' AND c.kind = ?'
        args.append(f['kind'])
    if f['cat'].isdigit():
        sql += ' AND c.id IN (SELECT center_id FROM center_categories WHERE category_id = ?)'
        args.append(int(f['cat']))
    if f['area'] in AREAS:
        sql += ' AND c.area = ?'
        args.append(f['area'])
    if f['brand'] in BRANDS:
        sql += ' AND (c.brands = ? OR c.brands LIKE ?)'
        args += [ALL_BRANDS, f'%{f["brand"]}%']
    if f['q']:
        sql += ' AND (c.name LIKE ? OR c.description LIKE ? OR c.services LIKE ? OR c.address LIKE ?)'
        args += [f'%{f["q"]}%'] * 4
    order = {'reviews': 'reviews_count DESC, rating DESC', 'name': 'c.name', 'new': 'c.id DESC'}.get(
        f['sort'], 'rating IS NULL, rating DESC, reviews_count DESC')
    rows = query(f'{sql} ORDER BY c.certified DESC, {order}' if f['sort'] in ('', 'rating') else f'{sql} ORDER BY {order}', args)
    if f['open']:
        rows = [row for row in rows if open_state(row)[0]]
    all_cats = query('SELECT * FROM categories ORDER BY kind DESC, id')
    return render_template('centers/centers.html', centers=rows, f=f, cats=center_categories([c['id'] for c in rows]),
                           all_cats=all_cats, favs=favorite_ids(me), my_area=me['area'] if me and me['role'] == 'user' else None)


@app.route('/centers/<int:center_id>', methods=['GET', 'POST'])
def center(center_id):
    me = current_user()
    item = query(CENTERS_SQL + ' WHERE c.id = ?', (center_id,), one=True) or abort(404)
    if not item['is_active'] and not (me and me['role'] == 'admin'):
        abort(404)
    mine = query('SELECT * FROM reviews WHERE center_id = ? AND user_id = ?', (center_id, me['id']), one=True) if me else None
    if request.method == 'POST':                     # add or update my review
        if not me:
            return redirect(url_for('login', next=request.path))
        if me['role'] != 'user':
            abort(403)
        rating = request.form.get('rating', type=int)
        comment = request.form.get('comment', '').strip()[:600]
        if rating not in range(1, 6):
            flash('اختار عدد النجوم الأول.', 'error')
        else:
            if mine:
                execute('UPDATE reviews SET rating = ?, comment = ?, created_at = ? WHERE id = ?', (rating, comment or None, now_text(), mine['id']))
                flash('اتعدّل تقييمك. شكرًا!', 'success')
            else:
                execute('INSERT INTO reviews (center_id, user_id, rating, comment, created_at) VALUES (?, ?, ?, ?, ?)',
                        (center_id, me['id'], rating, comment or None, now_text()))
                flash('شكرًا على تقييمك! كده بتساعد غيرك يختار صح.', 'success')
            return redirect(url_for('center', center_id=center_id) + '#reviews')
    reviews = query('''SELECT r.*, u.name FROM reviews r JOIN users u ON u.id = r.user_id WHERE r.center_id = ?
                       ORDER BY r.created_at DESC, r.id DESC''', (center_id,))
    spread = {n: 0 for n in range(5, 0, -1)}
    for review in reviews:
        spread[review['rating']] += 1
    similar = query(CENTERS_SQL + ' WHERE c.is_active = 1 AND c.id != ? AND c.kind = ? AND c.area = ? LIMIT 3',
                    (center_id, item['kind'], item['area']))
    if not similar:
        similar = query(CENTERS_SQL + ' WHERE c.is_active = 1 AND c.id != ? AND c.kind = ? ORDER BY rating DESC LIMIT 3',
                        (center_id, item['kind']))
    return render_template('center/center.html', c=item, categories=center_categories([center_id])[center_id], reviews=reviews,
                           spread=spread, mine=mine, similar=similar, similar_cats=center_categories([s['id'] for s in similar]),
                           favs=favorite_ids(me))


@app.route('/centers/<int:center_id>/favorite', methods=['POST'])
@user_required
def favorite_toggle(center_id):
    me = current_user()
    item = query('SELECT * FROM centers WHERE id = ? AND is_active = 1', (center_id,), one=True) or abort(404)
    if query('SELECT 1 FROM favorites WHERE user_id = ? AND center_id = ?', (me['id'], center_id), one=True):
        execute('DELETE FROM favorites WHERE user_id = ? AND center_id = ?', (me['id'], center_id))
        flash(f'اتشال «{item["name"]}» من المحفوظات.', 'success')
    else:
        execute('INSERT INTO favorites (user_id, center_id, created_at) VALUES (?, ?, ?)', (me['id'], center_id, now_text()))
        flash(f'اتحفظ «{item["name"]}» في المحفوظات.', 'success')
    return redirect(safe_back(url_for('center', center_id=center_id)))


@app.route('/awareness')
def awareness():
    topic = request.args.get('topic', '')
    sql, args = 'SELECT * FROM tips', []
    if topic in TIP_TOPICS:
        sql += ' WHERE topic = ?'
        args.append(topic)
    return render_template('awareness/awareness.html', tips=query(sql + ' ORDER BY id DESC', args), topic=topic,
                           lights=WARNING_LIGHTS)


@app.route('/awareness/<int:tip_id>')
def tip(tip_id):
    item = query('SELECT * FROM tips WHERE id = ?', (tip_id,), one=True) or abort(404)
    more = query('SELECT * FROM tips WHERE id != ? ORDER BY topic = ? DESC, id DESC LIMIT 3', (tip_id, item['topic']))
    return render_template('tip/tip.html', t=item, more=more)


@app.route('/about', methods=['GET', 'POST'])
def about():
    me = current_user()
    if request.method == 'POST':                     # «قيّم النظام»
        form = form_values('name', 'text')
        rating = request.form.get('rating', type=int)
        name = me['name'] if me else form['name']
        errors = []
        if not 2 <= len(name) <= 60:
            errors.append('اكتب اسمك.')
        if rating not in range(1, 6):
            errors.append('اختار تقييمك من 1 لـ 5 نجوم.')
        if not 5 <= len(form['text']) <= 800:
            errors.append('اكتب رأيك في سطر على الأقل.')
        if errors:
            flash_errors(errors)
        else:
            execute('INSERT INTO feedback (user_id, name, rating, text, created_at) VALUES (?, ?, ?, ?, ?)',
                    (me['id'] if me else None, name, rating, form['text'], now_text()))
            flash('وصل رأيك، شكرًا إنك بتساعدنا نتحسن! 💚', 'success')
            return redirect(url_for('about') + '#feedback')
    stats = {'centers': count('SELECT COUNT(*) FROM centers WHERE is_active = 1'), 'users': count("SELECT COUNT(*) FROM users WHERE role = 'user'"),
             'tips': count('SELECT COUNT(*) FROM tips'), 'reviews': count('SELECT COUNT(*) FROM reviews')}
    return render_template('about/about.html', stats=stats)


# ---------------------------------------------------------------------------
# User pages: garage, favorites, requests, notifications, profile
# ---------------------------------------------------------------------------

def car_form_errors(form):
    errors = []
    if form['brand'] not in BRANDS and not 2 <= len(form['brand']) <= 30:
        errors.append('اختار ماركة العربية.')
    if not 1 <= len(form['model']) <= 40:
        errors.append('اكتب موديل العربية.')
    if not form['year'].isdigit() or not 1980 <= int(form['year']) <= date.today().year + 1:
        errors.append('سنة الصنع مش صحيحة.')
    if not form['km'].isdigit() or int(form['km']) > 2_000_000:
        errors.append('اكتب عدّاد الكيلومترات بالأرقام.')
    if len(form['plate']) > 20:
        errors.append('رقم اللوحة طويل.')
    return errors


@app.route('/garage', methods=['GET', 'POST'])
@user_required
def garage():
    me = current_user()
    form = form_values('brand', 'model', 'year', 'plate', 'km')
    if request.method == 'POST':                     # add a car
        errors = car_form_errors(form)
        if count('SELECT COUNT(*) FROM cars WHERE user_id = ?', (me['id'],)) >= 5:
            errors.append('أقصى عدد 5 عربيات.')
        if errors:
            flash_errors(errors)
        else:
            car_id = execute('INSERT INTO cars (user_id, brand, model, year, plate, km, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)',
                             (me['id'], form['brand'], form['model'], int(form['year']), form['plate'] or None, int(form['km']),
                              now_text())).lastrowid
            flash('اتضافت عربيتك! سجّل آخر صيانة عملتها عشان نحسبلك الجاي.', 'success')
            return redirect(url_for('car', car_id=car_id))
    cars = []
    for car in query('SELECT * FROM cars WHERE user_id = ? ORDER BY id', (me['id'],)):
        schedule = car_schedule(car)
        cars.append({'car': car, 'schedule': schedule, 'health': car_health(schedule),
                     'due': [i for i in schedule if i['state'] in ('overdue', 'soon')]})
    return render_template('garage/garage.html', cars=cars, form=form)


def load_car(car_id):
    return query('SELECT * FROM cars WHERE id = ? AND user_id = ?', (car_id, current_user()['id']), one=True) or abort(404)


@app.route('/garage/<int:car_id>', methods=['GET', 'POST'])
@user_required
def car(car_id):
    item = load_car(car_id)
    form = form_values('service', 'day', 'km', 'cost', 'center_id', 'note')
    if request.method == 'POST':                     # log a service
        errors = []
        day = parse_day(form['day'])
        if form['service'] not in PLAN:
            errors.append('اختار نوع الصيانة.')
        if not day or day > date.today():
            errors.append('التاريخ مش صحيح (ما ينفعش يكون في المستقبل).')
        if not form['km'].isdigit():
            errors.append('اكتب العدّاد وقت الصيانة.')
        if form['cost'] and not form['cost'].isdigit():
            errors.append('التكلفة بالأرقام بس.')
        center_id = int(form['center_id']) if form['center_id'].isdigit() else None
        if center_id and not query('SELECT 1 FROM centers WHERE id = ?', (center_id,), one=True):
            center_id = None
        if errors:
            flash_errors(errors)
        else:
            km = int(form['km'])
            execute('''INSERT INTO services_log (car_id, service, day, km, cost, center_id, note, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                    (car_id, form['service'], day.isoformat(), km, int(form['cost']) if form['cost'] else None, center_id,
                     form['note'][:200] or None, now_text()))
            if km > item['km']:
                execute('UPDATE cars SET km = ? WHERE id = ?', (km, car_id))
            flash(f'اتسجلت «{PLAN[form["service"]]["name"]}». 👌', 'success')
            return redirect(url_for('car', car_id=car_id))
    schedule = car_schedule(item)
    log = query('''SELECT l.*, c.name AS center_name FROM services_log l LEFT JOIN centers c ON c.id = l.center_id
                   WHERE l.car_id = ? ORDER BY l.day DESC, l.id DESC''', (car_id,))
    spent = sum(row['cost'] or 0 for row in log)
    return render_template('car/car.html', car=item, schedule=schedule, health=car_health(schedule), log=log, spent=spent,
                           form=form, centers=query("SELECT id, name FROM centers WHERE is_active = 1 AND kind = 'service' ORDER BY name"),
                           preset=request.args.get('service', ''))


@app.route('/garage/<int:car_id>/km', methods=['POST'])
@user_required
def car_km(car_id):
    item = load_car(car_id)
    km = request.form.get('km', '').strip()
    if not km.isdigit() or int(km) > 2_000_000:
        flash('اكتب العدّاد بالأرقام.', 'error')
    elif int(km) < item['km']:
        flash('العدّاد الجديد أقل من القديم.', 'error')
    else:
        execute('UPDATE cars SET km = ? WHERE id = ?', (int(km), car_id))
        flash('اتحدّث العدّاد.', 'success')
    return redirect(url_for('car', car_id=car_id))


@app.route('/garage/<int:car_id>/edit', methods=['POST'])
@user_required
def car_edit(car_id):
    load_car(car_id)
    form = form_values('brand', 'model', 'year', 'plate', 'km')
    errors = car_form_errors(form)
    if errors:
        flash_errors(errors)
    else:
        execute('UPDATE cars SET brand = ?, model = ?, year = ?, plate = ?, km = ? WHERE id = ?',
                (form['brand'], form['model'], int(form['year']), form['plate'] or None, int(form['km']), car_id))
        flash('اتعدّلت بيانات العربية.', 'success')
    return redirect(url_for('car', car_id=car_id))


@app.route('/garage/<int:car_id>/delete', methods=['POST'])
@user_required
def car_delete(car_id):
    item = load_car(car_id)
    execute('DELETE FROM cars WHERE id = ?', (car_id,))
    flash(f'اتشالت {item["brand"]} {item["model"]} من جراجك.', 'success')
    return redirect(url_for('garage'))


@app.route('/garage/<int:car_id>/log/<int:log_id>/delete', methods=['POST'])
@user_required
def log_delete(car_id, log_id):
    load_car(car_id)
    execute('DELETE FROM services_log WHERE id = ? AND car_id = ?', (log_id, car_id))
    flash('اتمسح السجل.', 'success')
    return redirect(url_for('car', car_id=car_id))


@app.route('/favorites')
@user_required
def favorites():
    me = current_user()
    rows = query(CENTERS_SQL + ' JOIN favorites f ON f.center_id = c.id WHERE f.user_id = ? AND c.is_active = 1 ORDER BY f.created_at DESC',
                 (me['id'],))
    return render_template('favorites/favorites.html', centers=rows, cats=center_categories([c['id'] for c in rows]),
                           favs=favorite_ids(me))


@app.route('/requests', methods=['GET', 'POST'])
@user_required
def my_requests():
    me = current_user()
    form = form_values('kind', 'name', 'area', 'address', 'phone', 'note')
    if request.method == 'POST':                     # «طلب إضافة مركز»
        errors = []
        if form['kind'] not in KINDS:
            errors.append('اختار نوع المكان: مركز صيانة ولا قطع غيار.')
        if not 3 <= len(form['name']) <= 80:
            errors.append('اكتب اسم المركز.')
        if form['area'] not in AREAS:
            errors.append('اختار المنطقة.')
        if form['phone'] and not valid_phone(form['phone']):
            errors.append('رقم الموبايل لازم يكون 11 رقم ويبدأ بـ 01.')
        if count("SELECT COUNT(*) FROM requests WHERE user_id = ? AND status = 'pending'", (me['id'],)) >= 5:
            errors.append('عندك 5 طلبات لسه تحت المراجعة، استنى لما الأدمن يراجعهم.')
        if errors:
            flash_errors(errors)
        else:
            execute('''INSERT INTO requests (user_id, kind, name, area, address, phone, note, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                    (me['id'], form['kind'], form['name'], form['area'], form['address'][:200] or None, form['phone'] or None,
                     form['note'][:500] or None, now_text()))
            notify_admins(f'{me["name"]} اقترح إضافة «{form["name"]}» في {form["area"]}.', url_for('admin_requests'))
            flash('وصل طلبك! هنراجعه ونبلغك أول ما المركز يتضاف.', 'success')
            return redirect(url_for('my_requests'))
    else:
        form['kind'] = request.args.get('kind', 'service')
        form['area'] = me['area'] or ''
    rows = query('SELECT * FROM requests WHERE user_id = ? ORDER BY id DESC', (me['id'],))
    return render_template('my_requests/my_requests.html', requests=rows, form=form)


@app.route('/notifications')
@login_required
def notifications():
    me = current_user()
    rows = query('SELECT * FROM notifications WHERE user_id = ? ORDER BY id DESC LIMIT 60', (me['id'],))
    execute('UPDATE notifications SET is_read = 1 WHERE user_id = ? AND is_read = 0', (me['id'],))
    return render_template('notifications/notifications.html', items=rows)


@app.route('/me', methods=['GET', 'POST'])
@login_required
def my_profile():
    me = current_user()
    if request.method == 'POST':
        form = form_values('name', 'phone', 'area', 'current_password', 'new_password')
        errors = []
        if not 3 <= len(form['name']) <= 60:
            errors.append('الاسم لازم يكون من 3 لـ 60 حرف.')
        if form['phone'] and not valid_phone(form['phone']):
            errors.append('رقم الموبايل لازم يكون 11 رقم ويبدأ بـ 01.')
        if form['area'] and form['area'] not in AREAS:
            errors.append('اختار منطقة من القائمة.')
        if form['new_password']:
            if not check_password_hash(me['password_hash'], form['current_password']):
                errors.append('كلمة المرور الحالية غلط.')
            elif len(form['new_password']) < PASSWORD_MIN:
                errors.append(f'كلمة المرور الجديدة لازم تكون {PASSWORD_MIN} حروف على الأقل.')
        if errors:
            flash_errors(errors)
        else:
            execute('UPDATE users SET name = ?, phone = ?, area = ? WHERE id = ?', (form['name'], form['phone'], form['area'] or None, me['id']))
            if form['new_password']:
                execute('UPDATE users SET password_hash = ? WHERE id = ?', (generate_password_hash(form['new_password']), me['id']))
            flash('اتحفظت بياناتك.', 'success')
            return redirect(url_for('my_profile'))
    stats = {}
    if me['role'] == 'user':
        stats = {'cars': count('SELECT COUNT(*) FROM cars WHERE user_id = ?', (me['id'],)),
                 'favorites': count('SELECT COUNT(*) FROM favorites WHERE user_id = ?', (me['id'],)),
                 'reviews': count('SELECT COUNT(*) FROM reviews WHERE user_id = ?', (me['id'],)),
                 'requests': count('SELECT COUNT(*) FROM requests WHERE user_id = ?', (me['id'],))}
    return render_template('my_profile/my_profile.html', stats=stats)


# ---------------------------------------------------------------------------
# Register, login, logout
# ---------------------------------------------------------------------------

def safe_next(default):
    target = request.values.get('next', '')
    return target if target.startswith('/') and not target.startswith('//') else default


@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user():
        return redirect(url_for('index'))
    form = form_values('name', 'email', 'phone', 'area', 'password', 'confirm')
    if request.method == 'POST':
        errors = []
        if not 3 <= len(form['name']) <= 60:
            errors.append('الاسم لازم يكون من 3 لـ 60 حرف.')
        if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', form['email']):
            errors.append('الإيميل مش صحيح.')
        elif query('SELECT 1 FROM users WHERE email = ?', (form['email'],), one=True):
            errors.append('الإيميل ده عليه حساب قبل كده. جرّب تسجّل دخول.')
        if not valid_phone(form['phone']):
            errors.append('رقم الموبايل لازم يكون 11 رقم ويبدأ بـ 01.')
        if form['area'] and form['area'] not in AREAS:
            errors.append('اختار منطقة من القائمة.')
        if len(form['password']) < PASSWORD_MIN:
            errors.append(f'كلمة المرور لازم تكون {PASSWORD_MIN} حروف على الأقل.')
        elif form['password'] != form['confirm']:
            errors.append('كلمتين المرور مش زي بعض.')
        if errors:
            flash_errors(errors)
        else:
            user_id = execute('INSERT INTO users (name, email, phone, area, password_hash, created_at) VALUES (?, ?, ?, ?, ?, ?)',
                              (form['name'], form['email'].lower(), form['phone'], form['area'] or None,
                               generate_password_hash(form['password']), now_text())).lastrowid
            session.clear()
            session['user_id'] = user_id
            notify(user_id, 'أهلًا بيك في عربيتي! ابدأ بإضافة عربيتك في «جراجي» عشان نفكّرك بمواعيد الصيانة.', url_for('garage'), 'fa-car')
            flash(f'أهلًا يا {first_name(form["name"])}! حسابك جاهز.', 'success')
            return redirect(safe_next(url_for('garage')))
    return render_template('register/register.html', form=form)


@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user():
        return redirect(url_for('index'))
    email = request.form.get('email', '').strip()
    if request.method == 'POST':
        user = query('SELECT * FROM users WHERE email = ?', (email,), one=True)
        if not user or not check_password_hash(user['password_hash'], request.form.get('password', '')):
            flash('الإيميل أو كلمة المرور غلط.', 'error')
        elif not user['is_active']:
            flash('الحساب ده موقوف. كلّم الإدارة.', 'error')
        else:
            session.clear()
            session['user_id'] = user['id']
            flash(f'أهلًا يا {first_name(user["name"])}!', 'success')
            return redirect(safe_next(url_for('admin_dashboard') if user['role'] == 'admin' else url_for('index')))
    return render_template('login/login.html', email=email)


@app.route('/logout', methods=['POST'])
def logout():
    session.clear()
    flash('اتسجل خروجك. نشوفك تاني!', 'success')
    return redirect(url_for('index'))


# ---------------------------------------------------------------------------
# Admin
# ---------------------------------------------------------------------------

@app.route('/admin')
@admin_required
def admin_dashboard():
    stats = {'service': count("SELECT COUNT(*) FROM centers WHERE kind = 'service'"),
             'parts': count("SELECT COUNT(*) FROM centers WHERE kind = 'parts'"),
             'users': count("SELECT COUNT(*) FROM users WHERE role = 'user'"),
             'cars': count('SELECT COUNT(*) FROM cars'),
             'reviews': count('SELECT COUNT(*) FROM reviews'),
             'avg': query('SELECT ROUND(AVG(rating), 1) AS a FROM reviews', one=True)['a'] or 0,
             'requests': count("SELECT COUNT(*) FROM requests WHERE status = 'pending'"),
             'tips': count('SELECT COUNT(*) FROM tips'),
             'feedback': query('SELECT ROUND(AVG(rating), 1) AS a, COUNT(*) AS n FROM feedback', one=True)}
    by_area = query('''SELECT area, SUM(kind = 'service') AS service, SUM(kind = 'parts') AS parts, COUNT(*) AS n
                       FROM centers WHERE is_active = 1 GROUP BY area ORDER BY n DESC''')
    by_cat = query('''SELECT k.name, k.icon, k.kind, COUNT(cc.center_id) AS n FROM categories k
                      LEFT JOIN center_categories cc ON cc.category_id = k.id GROUP BY k.id ORDER BY n DESC, k.id''')
    top = query(CENTERS_SQL + ' WHERE c.is_active = 1 AND rating IS NOT NULL ORDER BY rating DESC, reviews_count DESC LIMIT 5')
    by_service = query('SELECT service, COUNT(*) AS n FROM services_log GROUP BY service ORDER BY n DESC')
    pending = query('''SELECT r.*, u.name AS user_name FROM requests r JOIN users u ON u.id = r.user_id
                       WHERE r.status = 'pending' ORDER BY r.id DESC LIMIT 4''')
    return render_template('admin_dashboard/admin_dashboard.html', stats=stats, by_area=by_area, by_cat=by_cat, top=top,
                           by_service=by_service, pending=pending)


@app.route('/admin/centers')
@admin_required
def admin_centers():
    q = request.args.get('q', '').strip()
    kind = request.args.get('kind', '')
    sql, args = CENTERS_SQL + ' WHERE 1 = 1', []
    if kind in KINDS:
        sql += ' AND c.kind = ?'
        args.append(kind)
    if q:
        sql += ' AND (c.name LIKE ? OR c.area LIKE ? OR c.phone LIKE ?)'
        args += [f'%{q}%'] * 3
    return render_template('admin_centers/admin_centers.html', centers=query(sql + ' ORDER BY c.is_active DESC, c.id DESC', args),
                           q=q, kind=kind)


CENTER_FIELDS = ('kind', 'name', 'description', 'area', 'address', 'phone', 'whatsapp', 'open_time', 'close_time',
                 'closed_day', 'services', 'price_level')


@app.route('/admin/centers/new', methods=['GET', 'POST'])
@app.route('/admin/centers/<int:center_id>/edit', methods=['GET', 'POST'])
@admin_required
def center_form(center_id=None):
    item = query('SELECT * FROM centers WHERE id = ?', (center_id,), one=True) if center_id else None
    if center_id and not item:
        abort(404)
    from_request = query("SELECT * FROM requests WHERE id = ? AND status = 'pending'",
                         (request.values.get('request', type=int) or 0,), one=True)
    categories = query('SELECT * FROM categories ORDER BY kind DESC, id')
    if request.method == 'POST':
        form = form_values(*CENTER_FIELDS)
        form['brands'] = [b for b in request.form.getlist('brands') if b in BRANDS]
        form['categories'] = [int(c) for c in request.form.getlist('categories') if c.isdigit()]
        form['certified'] = 1 if request.form.get('certified') else 0
        form['is_active'] = 1 if request.form.get('is_active') else 0
        errors = []
        if form['kind'] not in KINDS:
            errors.append('اختار نوع المركز.')
        if not 3 <= len(form['name']) <= 80:
            errors.append('اكتب اسم المركز.')
        if not 10 <= len(form['description']) <= 600:
            errors.append('اكتب وصف للمركز (10 حروف على الأقل).')
        if form['area'] not in AREAS:
            errors.append('اختار المنطقة.')
        if not 5 <= len(form['address']) <= 200:
            errors.append('اكتب العنوان بالتفصيل.')
        if not valid_phone(form['phone']):
            errors.append('رقم التليفون لازم يكون 11 رقم ويبدأ بـ 01.')
        if form['whatsapp'] and not valid_phone(form['whatsapp']):
            errors.append('رقم الواتساب لازم يكون 11 رقم ويبدأ بـ 01.')
        if not valid_clock(form['open_time']) or not valid_clock(form['close_time']):
            errors.append('مواعيد الشغل مش صحيحة.')
        elif form['open_time'] == form['close_time']:
            errors.append('ميعاد الفتح زي ميعاد القفل.')
        if form['closed_day'] not in [str(d) for d in range(-1, 7)]:
            errors.append('يوم الأجازة مش صحيح.')
        if form['price_level'] not in ('1', '2', '3'):
            errors.append('اختار مستوى الأسعار.')
        kinds = {row['id']: row['kind'] for row in categories}
        form['categories'] = [c for c in form['categories'] if kinds.get(c) == form['kind']]
        if not form['categories']:
            errors.append('اختار قسم واحد على الأقل من أقسام النوع ده.')
        image, image_error = save_image(request.files.get('image'))
        if image_error:
            errors.append(image_error)
        if errors:
            delete_image(image)
            flash_errors(errors)
        else:
            values = (form['kind'], form['name'], form['description'], form['area'], form['address'], form['phone'],
                      form['whatsapp'] or None, form['open_time'], form['close_time'], int(form['closed_day']),
                      ', '.join(form['brands']) or ALL_BRANDS, form['services'][:2000] or None, int(form['price_level']),
                      form['certified'], form['is_active'])
            db = get_db()
            with db:
                if item:
                    db.execute('''UPDATE centers SET kind = ?, name = ?, description = ?, area = ?, address = ?, phone = ?, whatsapp = ?,
                                  open_time = ?, close_time = ?, closed_day = ?, brands = ?, services = ?, price_level = ?, certified = ?,
                                  is_active = ? WHERE id = ?''', values + (item['id'],))
                    if image:
                        db.execute('UPDATE centers SET image = ? WHERE id = ?', (image, item['id']))
                    new_id = item['id']
                    db.execute('DELETE FROM center_categories WHERE center_id = ?', (new_id,))
                else:
                    new_id = db.execute('''INSERT INTO centers (kind, name, description, area, address, phone, whatsapp, open_time,
                                           close_time, closed_day, brands, services, price_level, certified, is_active, image,
                                           added_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                                        values + (image, current_user()['id'], now_text())).lastrowid
                for cat in form['categories']:
                    db.execute('INSERT INTO center_categories (center_id, category_id) VALUES (?, ?)', (new_id, cat))
            if item and image:
                delete_image(item['image'])
            if from_request and not item:
                execute("UPDATE requests SET status = 'added', center_id = ? WHERE id = ?", (new_id, from_request['id']))
                notify(from_request['user_id'], f'«{form["name"]}» اللي اقترحته اتضاف للموقع. شكرًا على مساعدتك! 🎉',
                       url_for('center', center_id=new_id), 'fa-check-circle')
            flash(f'اتحفظ «{form["name"]}».', 'success')
            return redirect(url_for('center', center_id=new_id))
    elif item:
        form = {key: item[key] if item[key] is not None else '' for key in CENTER_FIELDS}
        form.update(brands=brand_list(item['brands']), certified=item['certified'], is_active=item['is_active'],
                    categories=[row['id'] for row in center_categories([item['id']])[item['id']]])
    else:
        form = {key: '' for key in CENTER_FIELDS}
        form.update(kind='service', open_time='09:00', close_time='21:00', closed_day='4', price_level='2', brands=[],
                    categories=[], certified=0, is_active=1)
        if from_request:
            form.update(kind=from_request['kind'], name=from_request['name'], area=from_request['area'],
                        address=from_request['address'] or '', phone=from_request['phone'] or '', description=from_request['note'] or '')
    form['closed_day'] = str(form['closed_day'])
    form['price_level'] = str(form['price_level'])
    return render_template('center_form/center_form.html', item=item, form=form, categories=categories, from_request=from_request)


@app.route('/admin/centers/<int:center_id>/toggle', methods=['POST'])
@admin_required
def center_toggle(center_id):
    item = query('SELECT * FROM centers WHERE id = ?', (center_id,), one=True) or abort(404)
    execute('UPDATE centers SET is_active = ? WHERE id = ?', (0 if item['is_active'] else 1, center_id))
    flash(f'«{item["name"]}» اتخفى من الموقع.' if item['is_active'] else f'«{item["name"]}» رجع يظهر.', 'success')
    return redirect(safe_back(url_for('admin_centers')))


@app.route('/admin/centers/<int:center_id>/delete', methods=['POST'])
@admin_required
def center_delete(center_id):
    item = query('SELECT * FROM centers WHERE id = ?', (center_id,), one=True) or abort(404)
    execute('DELETE FROM centers WHERE id = ?', (center_id,))     # its reviews and favorites go too
    delete_image(item['image'])
    flash(f'اتحذف «{item["name"]}».', 'success')
    return redirect(url_for('admin_centers'))


@app.route('/admin/requests')
@admin_required
def admin_requests():
    status = request.args.get('status', 'pending')
    sql, args = '''SELECT r.*, u.name AS user_name, u.email AS user_email, c.name AS center_name FROM requests r
                   JOIN users u ON u.id = r.user_id LEFT JOIN centers c ON c.id = r.center_id''', []
    if status in REQUEST_STATUSES:
        sql += ' WHERE r.status = ?'
        args.append(status)
    counts = {row['status']: row['n'] for row in query('SELECT status, COUNT(*) AS n FROM requests GROUP BY status')}
    return render_template('admin_requests/admin_requests.html', requests=query(sql + ' ORDER BY r.id DESC', args),
                           status=status, counts=counts)


@app.route('/admin/requests/<int:request_id>/reject', methods=['POST'])
@admin_required
def request_reject(request_id):
    item = query("SELECT * FROM requests WHERE id = ? AND status = 'pending'", (request_id,), one=True) or abort(404)
    note = request.form.get('notes', '').strip()[:300] or None
    execute("UPDATE requests SET status = 'rejected', admin_note = ? WHERE id = ?", (note, request_id))
    notify(item['user_id'], f'للأسف مش هنقدر نضيف «{item["name"]}» دلوقتي.{" السبب: " + note if note else ""}',
           url_for('my_requests'), 'fa-times-circle')
    flash(f'اترفض طلب «{item["name"]}».', 'success')
    return redirect(url_for('admin_requests'))


@app.route('/admin/categories', methods=['GET', 'POST'])
@admin_required
def admin_categories():
    editing = query('SELECT * FROM categories WHERE id = ?', (request.values.get('edit', type=int) or 0,), one=True)
    form = form_values('kind', 'name', 'icon', 'description')
    if request.method == 'POST':
        errors = []
        if form['kind'] not in KINDS:
            errors.append('اختار النوع.')
        if not 2 <= len(form['name']) <= 40:
            errors.append('اكتب اسم القسم.')
        elif query('SELECT 1 FROM categories WHERE kind = ? AND name = ? AND id != ?',
                   (form['kind'], form['name'], editing['id'] if editing else 0), one=True):
            errors.append('في قسم بنفس الاسم.')
        form['icon'] = form['icon'] if form['icon'] in CATEGORY_ICONS else 'fa-wrench'
        if editing and form['kind'] != editing['kind'] and count('SELECT COUNT(*) FROM center_categories WHERE category_id = ?', (editing['id'],)):
            errors.append('مينفعش تغيّر نوع قسم فيه مراكز.')
        if errors:
            flash_errors(errors)
        else:
            values = (form['kind'], form['name'], form['icon'], form['description'][:200] or None)
            if editing:
                execute('UPDATE categories SET kind = ?, name = ?, icon = ?, description = ? WHERE id = ?', values + (editing['id'],))
                flash('اتعدّل القسم.', 'success')
            else:
                execute('INSERT INTO categories (kind, name, icon, description) VALUES (?, ?, ?, ?)', values)
                flash('اتضاف القسم.', 'success')
            return redirect(url_for('admin_categories'))
    elif editing:
        form = {key: editing[key] or '' for key in ('kind', 'name', 'icon', 'description')}
    else:
        form['kind'] = form['kind'] or 'service'
    rows = query('SELECT k.*, (SELECT COUNT(*) FROM center_categories cc WHERE cc.category_id = k.id) AS n FROM categories k ORDER BY k.kind DESC, k.id')
    return render_template('admin_categories/admin_categories.html', categories=rows, form=form, editing=editing)


@app.route('/admin/categories/<int:category_id>/delete', methods=['POST'])
@admin_required
def category_delete(category_id):
    item = query('SELECT * FROM categories WHERE id = ?', (category_id,), one=True) or abort(404)
    used = count('SELECT COUNT(*) FROM center_categories WHERE category_id = ?', (category_id,))
    if used:
        flash(f'مينفعش تحذف «{item["name"]}» لأن فيه {used} مركز.', 'error')
    else:
        execute('DELETE FROM categories WHERE id = ?', (category_id,))
        flash(f'اتحذف قسم «{item["name"]}».', 'success')
    return redirect(url_for('admin_categories'))


@app.route('/admin/tips', methods=['GET', 'POST'])
@admin_required
def admin_tips():
    editing = query('SELECT * FROM tips WHERE id = ?', (request.values.get('edit', type=int) or 0,), one=True)
    form = form_values('topic', 'title', 'summary', 'body', 'icon', 'minutes')
    if request.method == 'POST':
        errors = []
        if form['topic'] not in TIP_TOPICS:
            errors.append('اختار الموضوع.')
        if not 5 <= len(form['title']) <= 100:
            errors.append('اكتب عنوان النصيحة.')
        if not 10 <= len(form['summary']) <= 200:
            errors.append('اكتب ملخص قصير (10 لـ 200 حرف).')
        if len(form['body']) < 20:
            errors.append('اكتب محتوى النصيحة.')
        form['icon'] = form['icon'] if form['icon'] in TIP_ICONS else 'fa-lightbulb'
        minutes = int(form['minutes']) if form['minutes'].isdigit() and 1 <= int(form['minutes']) <= 30 else 2
        if errors:
            flash_errors(errors)
        else:
            values = (form['topic'], form['title'], form['summary'], form['body'][:5000], form['icon'], minutes)
            if editing:
                execute('UPDATE tips SET topic = ?, title = ?, summary = ?, body = ?, icon = ?, minutes = ? WHERE id = ?', values + (editing['id'],))
                flash('اتعدّلت النصيحة.', 'success')
            else:
                execute('INSERT INTO tips (topic, title, summary, body, icon, minutes, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)', values + (now_text(),))
                flash('اتنشرت النصيحة.', 'success')
            return redirect(url_for('admin_tips'))
    elif editing:
        form = {key: str(editing[key]) for key in ('topic', 'title', 'summary', 'body', 'icon', 'minutes')}
    else:
        form.update(topic=form['topic'] or 'periodic', minutes=form['minutes'] or '2')
    return render_template('admin_tips/admin_tips.html', tips=query('SELECT * FROM tips ORDER BY id DESC'), form=form, editing=editing)


@app.route('/admin/tips/<int:tip_id>/delete', methods=['POST'])
@admin_required
def tip_delete(tip_id):
    item = query('SELECT * FROM tips WHERE id = ?', (tip_id,), one=True) or abort(404)
    execute('DELETE FROM tips WHERE id = ?', (tip_id,))
    flash(f'اتحذفت «{item["title"]}».', 'success')
    return redirect(url_for('admin_tips'))


@app.route('/admin/users')
@admin_required
def admin_users():
    q = request.args.get('q', '').strip()
    sql, args = '''SELECT u.*, (SELECT COUNT(*) FROM cars c WHERE c.user_id = u.id) AS cars_count,
                          (SELECT COUNT(*) FROM reviews r WHERE r.user_id = u.id) AS reviews_count,
                          (SELECT COUNT(*) FROM requests q WHERE q.user_id = u.id) AS requests_count
                   FROM users u WHERE u.role != 'admin' ''', []
    if q:
        sql += ' AND (u.name LIKE ? OR u.email LIKE ? OR u.phone LIKE ?)'
        args += [f'%{q}%'] * 3
    return render_template('admin_users/admin_users.html', users=query(sql + ' ORDER BY u.is_active, u.id DESC', args), q=q)


@app.route('/admin/users/<int:user_id>/toggle', methods=['POST'])
@admin_required
def admin_user_toggle(user_id):
    person = query("SELECT * FROM users WHERE id = ? AND role != 'admin'", (user_id,), one=True) or abort(404)
    execute('UPDATE users SET is_active = ? WHERE id = ?', (0 if person['is_active'] else 1, user_id))
    flash(f'اتوقف حساب {person["name"]}.' if person['is_active'] else f'رجع حساب {person["name"]} شغال.', 'success')
    return redirect(safe_back(url_for('admin_users')))


@app.route('/admin/users/<int:user_id>/delete', methods=['POST'])
@admin_required
def admin_user_delete(user_id):
    person = query("SELECT * FROM users WHERE id = ? AND role != 'admin'", (user_id,), one=True) or abort(404)
    execute('DELETE FROM users WHERE id = ?', (user_id,))      # their cars, reviews, requests and favorites go too
    flash(f'اتحذف حساب {person["name"]}.', 'success')
    return redirect(url_for('admin_users'))


@app.route('/admin/reviews')
@admin_required
def admin_reviews():
    tab = request.args.get('tab', 'reviews')
    stars = request.args.get('stars', type=int)
    sql, args = '''SELECT r.*, u.name AS user_name, c.name AS center_name FROM reviews r JOIN users u ON u.id = r.user_id
                   JOIN centers c ON c.id = r.center_id''', []
    if stars in range(1, 6):
        sql += ' WHERE r.rating = ?'
        args.append(stars)
    return render_template('admin_reviews/admin_reviews.html', tab=tab, stars=stars,
                           reviews=query(sql + ' ORDER BY r.created_at DESC, r.id DESC', args),
                           feedback=query('SELECT * FROM feedback ORDER BY id DESC'))


@app.route('/admin/reviews/<int:review_id>/delete', methods=['POST'])
@admin_required
def review_delete(review_id):
    query('SELECT 1 FROM reviews WHERE id = ?', (review_id,), one=True) or abort(404)
    execute('DELETE FROM reviews WHERE id = ?', (review_id,))
    flash('اتحذف التقييم.', 'success')
    return redirect(safe_back(url_for('admin_reviews')))


@app.route('/admin/feedback/<int:feedback_id>/delete', methods=['POST'])
@admin_required
def feedback_delete(feedback_id):
    execute('DELETE FROM feedback WHERE id = ?', (feedback_id,))
    flash('اتحذف الرأي.', 'success')
    return redirect(url_for('admin_reviews', tab='feedback'))


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

ERRORS = {
    400: ('الطلب مش مكتمل', 'يمكن الصفحة فضلت مفتوحة كتير. حدّث الصفحة وجرّب تاني.'),
    403: ('مش مسموح', 'الصفحة أو العملية دي مش متاحة لحسابك.'),
    404: ('الصفحة مش موجودة', 'يمكن الرابط غلط أو المركز اتشال.'),
    413: ('الصورة كبيرة', 'أكبر حجم للصورة 5 ميجا.'),
}


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(413)
def show_error(error):
    title, text = ERRORS[error.code]
    return render_template('error/error.html', code=error.code, title=title, text=text), error.code


init_db()

if __name__ == '__main__':
    app.run(debug=True)
