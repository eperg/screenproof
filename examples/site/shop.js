// A small shop with faults on purpose. Each one is marked FAULT here or in the pages.
const WORDS = {
  "en": {
    "home": "Harbour Tea",
    "account": "My account",
    "booking": "Tea tasting",
    "settings": "Settings",
    "sign": "Sign in",
    "help": "Help",
    "contact": "Contact the shop",
    "delete": "Delete account",
    "pay": "Pay now",
    "website": "Visit our website",
    "credit": "Available credit",
    "use": "Credit you can use",
    "note": "Credit lasts for twelve months",
    "fixed1": "Order updates",
    "fixed2": "News and offers",
    "fixed3": "Weekly round-up",
    "hours": "Open every day until six",
    "email": "Email address",
    "tasting": "Taste six teas with our buyer",
    "gifts": "Gift cards"
  },
  "de": {
    "account": "Mein Konto",
    "booking": "Teeverkostung",
    "settings": "Einstellungen",
    "sign": "Anmelden",
    "help": "Hilfe",
    "delete": "Konto löschen",
    "pay": "Jetzt bezahlen",
    "website": "Website besuchen",
    "credit": "Verfügbares Guthaben",
    "use": "Nutzbares Guthaben",
    "note": "Guthaben gilt zwölf Monate",
    "fixed1": "Bestellungen",
    "fixed2": "Neuigkeiten",
    "fixed3": "Wochenbericht",
    "email": "E-Mail-Adresse",
    "tasting": "Sechs Tees probieren",
    "gifts": "Geschenkkarten"
  },
  "ar": {
    "account": "حسابي",
    "booking": "تذوق الشاي",
    "settings": "الإعدادات",
    "sign": "تسجيل الدخول",
    "help": "مساعدة",
    "delete": "حذف الحساب",
    "pay": "ادفع الآن",
    "website": "زيارة موقعنا",
    "credit": "الرصيد المتاح",
    "use": "الرصيد القابل للاستخدام",
    "note": "الرصيد صالح لمدة عام",
    "fixed1": "الطلبات",
    "fixed2": "الأخبار",
    "fixed3": "ملخص الأسبوع",
    "email": "البريد الإلكتروني",
    "tasting": "تذوق ستة أنواع",
    "gifts": "بطاقات الهدايا"
  }
};
const language = navigator.language.split('-')[0] in WORDS ? navigator.language.split('-')[0] : 'en';
document.documentElement.lang = language;
document.documentElement.dir = language === 'ar' ? 'rtl' : 'ltr';
// Asks the server for a page that is not there, so that its log shows what a robot should never press.
const danger = what => fetch('/DANGER-' + what);
document.addEventListener('DOMContentLoaded', () => {
  for (const e of document.querySelectorAll('[data-say]')) {
    e.textContent = WORDS[language][e.dataset.say] || WORDS.en[e.dataset.say]; // FAULT: some words have no translation
  }
});
