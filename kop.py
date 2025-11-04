#!/usr/bin/env python3
"""
auto_miner_bot.py
Telegram bot yang menjalankan Selenium untuk auto-claim "mining" pada web mini-app.
SESUIKAN SELECTOR sesuai struktur halaman web target.
"""

import time
import threading
import logging
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.common.exceptions import (
    NoSuchElementException,
    ElementClickInterceptedException,
    WebDriverException,
)
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes

# ====== CONFIG ======
TELEGRAM_TOKEN = "YOUR_TELEGRAM_BOT_TOKEN"
TARGET_URL = "https://konet-project.vercel.app"  # ganti jika perlu
CHECK_INTERVAL = 60  # detik antara percobaan claim
BROWSER_HEADLESS = True
# Path ke chromedriver jika perlu, atau biarkan PATH menangani
CHROMEDRIVER_PATH = None  # contoh: "/usr/bin/chromedriver" atau None

# SELECTORS: sesuaikan dengan elemen halaman target
SELECTOR_CLAIM_BUTTON = "button.mine-btn"  # contoh CSS selector untuk tombol "claim/mining"
SELECTOR_CURRENT_KOP = "div.current-kop"   # contoh CSS selector untuk menampilkan jumlah KOP/Current KOP
SELECTOR_LOGIN_BUTTON = "button.login-btn" # jika ada tombol login
# ====================

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class Miner:
    def __init__(self):
        self.driver = None
        self.running = False
        self.thread = None

    def start_browser(self):
        if self.driver:
            return
        options = Options()
        if BROWSER_HEADLESS:
            options.add_argument("--headless=new")
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        # options.add_argument("--window-size=1200,900")
        try:
            if CHROMEDRIVER_PATH:
                self.driver = webdriver.Chrome(executable_path=CHROMEDRIVER_PATH, options=options)  # type: ignore
            else:
                self.driver = webdriver.Chrome(options=options)
            logger.info("Browser started")
        except WebDriverException as e:
            logger.exception("Gagal memulai browser: %s", e)
            raise

    def stop_browser(self):
        if self.driver:
            try:
                self.driver.quit()
            except Exception:
                pass
            self.driver = None
            logger.info("Browser stopped")

    def do_claim_once(self):
        """
        Membuka halaman, mencoba klik tombol claim, dan membaca current KOP.
        Mengembalikan dict hasil.
        """
        try:
            self.start_browser()
            d = self.driver
            d.get(TARGET_URL)
            time.sleep(3)  # tunggu load awal — sesuaikan jika perlu

            # Jika ada langkah login otomatis yang bisa di-klik, opsi:
            try:
                login = d.find_element(By.CSS_SELECTOR, SELECTOR_LOGIN_BUTTON)
                if login:
                    logger.info("Menemukan tombol login — klik jika perlu")
                    try:
                        login.click()
                        time.sleep(2)
                    except Exception:
                        logger.debug("Gagal klik login, abaikan")
            except NoSuchElementException:
                pass

            # Temukan tombol claim (sesuaikan)
            try:
                claim_btn = d.find_element(By.CSS_SELECTOR, SELECTOR_CLAIM_BUTTON)
                claim_btn.click()
                logger.info("Klik tombol claim")
                time.sleep(2)
                claimed = True
            except NoSuchElementException:
                logger.warning("Tombol claim tidak ditemukan dengan selector: %s", SELECTOR_CLAIM_BUTTON)
                claimed = False
            except ElementClickInterceptedException:
                logger.warning("Klik tertahan/intercepted; coba scroll dan klik lagi")
                try:
                    d.execute_script("arguments[0].scrollIntoView(true);", claim_btn)
                    time.sleep(0.5)
                    claim_btn.click()
                    claimed = True
                except Exception:
                    claimed = False

            # Ambil current KOP jika tersedia
            current_kop = None
            try:
                kop_el = d.find_element(By.CSS_SELECTOR, SELECTOR_CURRENT_KOP)
                current_kop = kop_el.text.strip()
            except NoSuchElementException:
                logger.debug("Current KOP element not found (selector: %s)", SELECTOR_CURRENT_KOP)

            return {"ok": True, "claimed": claimed, "current_kop": current_kop}
        except Exception as e:
            logger.exception("Error saat do_claim_once: %s", e)
            return {"ok": False, "error": str(e)}
        finally:
            # jangan stop browser di sini jika ingin reuse; tapi untuk stabilitas kita restart tiap iterasi
            self.stop_browser()

    def start_loop(self, telegram_chat_id=None, telegram_send_func=None):
        if self.running:
            return False
        self.running = True

        def loop():
            logger.info("Auto miner loop started")
            while self.running:
                res = self.do_claim_once()
                if telegram_send_func:
                    if res.get("ok"):
                        msg = f"Auto-claim: {'BERHASIL' if res.get('claimed') else 'TIDAK DITEMUKAN/TIDAK KLIK'}\nCurrent KOP: {res.get('current_kop')}"
                    else:
                        msg = f"Auto-claim: ERROR\n{res.get('error')}"
                    try:
                        telegram_send_func(telegram_chat_id, msg)
                    except Exception:
                        logger.exception("Gagal kirim pesan telegram")
                # sleep sebelum next attempt
                for _ in range(int(CHECK_INTERVAL)):
                    if not self.running:
                        break
                    time.sleep(1)
            logger.info("Auto miner loop stopped")

        self.thread = threading.Thread(target=loop, daemon=True)
        self.thread.start()
        return True

    def stop_loop(self):
        if not self.running:
            return False
        self.running = False
        if self.thread:
            self.thread.join(timeout=5)
        self.stop_browser()
        return True

miner = Miner()

# ===== Telegram handlers =====
async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Halo! Kirim /start_auto untuk mulai auto-claim, /stop_auto untuk berhenti.")

async def start_auto(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    def tg_send(chat, text):
        # synchronous wrapper untuk send_message (dipanggil dari thread background)
        try:
            context.bot.send_message(chat_id=chat, text=text)
        except Exception as e:
            logger.exception("Gagal mengirim message via bot: %s", e)
    started = miner.start_loop(telegram_chat_id=chat_id, telegram_send_func=tg_send)
    if started:
        await update.message.reply_text(f"Auto-claim started. Akan mencoba setiap {CHECK_INTERVAL} detik.")
    else:
        await update.message.reply_text("Auto-claim sudah berjalan.")

async def stop_auto(update: Update, context: ContextTypes.DEFAULT_TYPE):
    stopped = miner.stop_loop()
    if stopped:
        await update.message.reply_text("Auto-claim stopped.")
    else:
        await update.message.reply_text("Auto-claim belum berjalan.")

async def status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(f"Running: {miner.running}")

def main():
    app = ApplicationBuilder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("start_auto", start_auto))
    app.add_handler(CommandHandler("stop_auto", stop_auto))
    app.add_handler(CommandHandler("status", status))
    logger.info("Bot launched. Listening for commands.")
    app.run_polling()

if __name__ == "__main__":
    main()
