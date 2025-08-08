from websocket import WebSocketApp
import json
import pandas as pd
import threading
import os
import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
from keep_alive import keep_alive
from collections import defaultdict
import datetime

# Mantener activo en Replit
keep_alive()

# === Variables de entorno ===
DERIV_API_TOKEN = os.environ['DERIV_API_TOKEN']
TELEGRAM_BOT_TOKEN = os.environ['TELEGRAM_BOT_TOKEN']
CHAT_ID = os.environ['CHAT_ID']

DEFAULT_OFFSET = 0.20
DEFAULT_EMA = 21

TOUCH_OFFSET = float(os.environ.get('TOUCH_OFFSET', DEFAULT_OFFSET))
EMA_PERIOD = int(os.environ.get('EMA_PERIOD', DEFAULT_EMA))

bot = telebot.TeleBot(TELEGRAM_BOT_TOKEN)

# Símbolos y Timeframes disponibles
ALL_SYMBOLS = [
    "BOOM1000", "BOOM600", "BOOM500", "BOOM300N",
    "CRASH1000", "CRASH600", "CRASH500", "CRASH300N"
]

ALL_TIMEFRAMES = {
    "H1": 3600,
    "H4": 14400
}

# Estado inicial
enabled_symbols = ALL_SYMBOLS.copy()
enabled_timeframes = {"H1": ALL_TIMEFRAMES["H1"]}

last_alert_candle = defaultdict(dict)
notifications_enabled = True

def calculate_ema(prices, period):
    if prices.empty:
        return None
    return prices.ewm(span=period, adjust=False).mean().iloc[-1]

def send_alert(symbol, tf_name, current_price, ema):
    print(f"[Alerta] Enviando alerta para {symbol} {tf_name} — Precio: {current_price}, EMA: {ema}")
    mensaje_alerta = (
        "📢 *ALERTA TOQUE EMA 21*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"📌 *Símbolo:* {symbol}\n"
        f"⏱️ *Timeframe:* {tf_name}\n"
        f"📈 *Precio actual:* {round(float(current_price), 2)}\n"
        f"📊 *EMA(21):* {round(float(ema), 2)}\n"
        f"🕒 *Hora:* {datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d %H:%M:%S')} UTC\n"
        "⚡ *Estado:* Primer toque de EMA 21 en vela actual\n"
        "━━━━━━━━━━━━━━━━━━"
    )
    bot.send_message(CHAT_ID, mensaje_alerta, parse_mode="Markdown")

def subscribe_ticks(symbol, tf_name, tf_seconds):
    closes = []

    url = "wss://ws.binaryws.com/websockets/v3?app_id=1089"

    def on_message(ws, message):
        global last_alert_candle
        data = json.loads(message)

        if "tick" in data:
            price = float(data['tick']['quote'])
            epoch = data['tick']['epoch']
            candle_index = epoch // tf_seconds

            print(f"[Tick] {symbol} {tf_name} - Precio: {price} - Tiempo: {datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc)} UTC")

            closes.append(price)
            if len(closes) > EMA_PERIOD * 3:
                closes.pop(0)

            ema = calculate_ema(pd.Series(closes), EMA_PERIOD)

            if ema is not None and abs(price - ema) <= TOUCH_OFFSET:
                if last_alert_candle[symbol].get(tf_name) != candle_index:
                    if notifications_enabled:
                        send_alert(symbol, tf_name, price, ema)
                    last_alert_candle[symbol][tf_name] = candle_index

        elif "error" in data:
            print(f"[Error API] {symbol}: {data['error']['message']}")

    def on_open(ws):
        print(f"[Conexión] WebSocket abierto para {symbol} {tf_name}")
        ws.send(json.dumps({"ticks": symbol}))

    def on_error(ws, error):
        print(f"[Error WS] {symbol} {tf_name}: {error}")

    def on_close(ws, close_status_code, close_msg):
        print(f"[Cierre WS] {symbol} {tf_name} - Código: {close_status_code} Mensaje: {close_msg}")

    ws = WebSocketApp(
        url,
        header=[f"Authorization: Bearer {DERIV_API_TOKEN}"],
        on_message=on_message,
        on_open=on_open,
        on_error=on_error,
        on_close=on_close
    )
    ws.run_forever()

def start_bot():
    for symbol in enabled_symbols:
        for tf_name, tf_seconds in enabled_timeframes.items():
            threading.Thread(target=subscribe_ticks, args=(symbol, tf_name, tf_seconds), daemon=True).start()

def build_menu_markup():
    markup = InlineKeyboardMarkup(row_width=4)

    # Comandos rápidos (botones cuadrados)
    quick_cmds = [
        ("/status", "status_cmd"),
        ("/setoffset", "setoffset_cmd"),
        ("/reset", "reset_cmd"),
        ("/toggleh4", "toggleh4_cmd"),
        ("/list", "list_cmd"),
        ("/precio", "precio_cmd")
    ]
    for label, callback in quick_cmds:
        markup.add(InlineKeyboardButton(label, callback_data=callback))

    markup.add(InlineKeyboardButton("─────────────", callback_data="separator"))

    # Timeframes toggle
    for tf in ALL_TIMEFRAMES:
        checked = "✅" if tf in enabled_timeframes else "❌"
        markup.add(InlineKeyboardButton(f"{checked} {tf}", callback_data=f"toggle_tf:{tf}"))

    markup.add(InlineKeyboardButton("─────────────", callback_data="separator"))

    # Símbolos toggle
    for symbol in ALL_SYMBOLS:
        checked = "✅" if symbol in enabled_symbols else "❌"
        markup.add(InlineKeyboardButton(f"{checked} {symbol}", callback_data=f"toggle_symbol:{symbol}"))

    markup.add(InlineKeyboardButton("Toggle Todos Símbolos", callback_data="toggle_all_symbols"))
    markup.add(InlineKeyboardButton(f"Notificaciones {'🔔 ON' if notifications_enabled else '🔕 OFF'}", callback_data="toggle_notifications"))

    return markup

@bot.message_handler(commands=['menu'])
def show_menu(message):
    bot.send_message(message.chat.id, "📋 *Menú Principal* - Usa los botones para controlar el bot:", parse_mode="Markdown", reply_markup=build_menu_markup())

@bot.callback_query_handler(func=lambda call: True)
def callback_query(call):
    global enabled_symbols, enabled_timeframes, notifications_enabled, TOUCH_OFFSET, EMA_PERIOD

    data = call.data

    if data.startswith("toggle_symbol:"):
        symbol = data.split(":")[1]
        if symbol in enabled_symbols:
            enabled_symbols.remove(symbol)
        else:
            enabled_symbols.append(symbol)
        bot.answer_callback_query(call.id, f"Símbolo {symbol} {'desactivado' if symbol not in enabled_symbols else 'activado'}.")
        bot.edit_message_reply_markup(chat_id=call.message.chat.id, message_id=call.message.message_id, reply_markup=build_menu_markup())

    elif data == "toggle_all_symbols":
        if set(enabled_symbols) == set(ALL_SYMBOLS):
            enabled_symbols.clear()
        else:
            enabled_symbols = ALL_SYMBOLS.copy()
        bot.answer_callback_query(call.id, "Toggle todos símbolos.")
        bot.edit_message_reply_markup(chat_id=call.message.chat.id, message_id=call.message.message_id, reply_markup=build_menu_markup())

    elif data.startswith("toggle_tf:"):
        tf = data.split(":")[1]
        if tf in enabled_timeframes:
            del enabled_timeframes[tf]
        else:
            enabled_timeframes[tf] = ALL_TIMEFRAMES[tf]
        bot.answer_callback_query(call.id, f"Timeframe {tf} {'desactivado' if tf not in enabled_timeframes else 'activado'}.")
        bot.edit_message_reply_markup(chat_id=call.message.chat.id, message_id=call.message.message_id, reply_markup=build_menu_markup())

    elif data == "toggle_notifications":
        notifications_enabled = not notifications_enabled
        bot.answer_callback_query(call.id, f"Notificaciones {'activadas' if notifications_enabled else 'desactivadas'}.")
        bot.edit_message_reply_markup(chat_id=call.message.chat.id, message_id=call.message.message_id, reply_markup=build_menu_markup())

    elif data == "status_cmd":
        status_msg = (
            f"🟢 *Estado Actual*\n\n"
            f"Notificaciones: {'🔔 ON' if notifications_enabled else '🔕 OFF'}\n"
            f"Margen (Offset): {TOUCH_OFFSET}\n"
            f"EMA Periodo: {EMA_PERIOD}\n"
            f"Timeframes activos: {', '.join(enabled_timeframes.keys()) if enabled_timeframes else 'Ninguno'}\n"
            f"Símbolos activos: {', '.join(enabled_symbols) if enabled_symbols else 'Ninguno'}"
        )
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, status_msg, parse_mode="Markdown")

    elif data == "setoffset_cmd":
        bot.answer_callback_query(call.id, "Para cambiar el margen usa el comando /setoffset seguido del valor, ejemplo: /setoffset 0.30")

    elif data == "reset_cmd":
        TOUCH_OFFSET = DEFAULT_OFFSET
        EMA_PERIOD = DEFAULT_EMA
        bot.answer_callback_query(call.id, "Margen y EMA restablecidos a valores por defecto.")
        bot.edit_message_reply_markup(chat_id=call.message.chat.id, message_id=call.message.message_id, reply_markup=build_menu_markup())

    elif data == "toggleh4_cmd":
        tf = "H4"
        if tf in enabled_timeframes:
            del enabled_timeframes[tf]
        else:
            enabled_timeframes[tf] = ALL_TIMEFRAMES[tf]
        bot.answer_callback_query(call.id, f"Timeframe {tf} {'desactivado' if tf not in enabled_timeframes else 'activado'}.")
        bot.edit_message_reply_markup(chat_id=call.message.chat.id, message_id=call.message.message_id, reply_markup=build_menu_markup())

    elif data == "list_cmd":
        list_msg = "📋 *Símbolos Activos:*\n"
        list_msg += "\n".join(f"- {s}" for s in enabled_symbols) if enabled_symbols else "No hay símbolos activos."
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, list_msg, parse_mode="Markdown")

    elif data == "precio_cmd":
        bot.answer_callback_query(call.id, "Para consultar precio y EMA, usa /precio <símbolo> H1|H4, ejemplo: /precio BOOM1000 H1")

    elif data == "separator":
        bot.answer_callback_query(call.id)

# Comandos Telegram para cambiar configuración
@bot.message_handler(commands=['status'])
def cmd_status(message):
    status_msg = (
        f"🟢 *Estado Actual*\n\n"
        f"Notificaciones: {'🔔 ON' if notifications_enabled else '🔕 OFF'}\n"
        f"Margen (Offset): {TOUCH_OFFSET}\n"
        f"EMA Periodo: {EMA_PERIOD}\n"
        f"Timeframes activos: {', '.join(enabled_timeframes.keys()) if enabled_timeframes else 'Ninguno'}\n"
        f"Símbolos activos: {', '.join(enabled_symbols) if enabled_symbols else 'Ninguno'}"
    )
    bot.send_message(message.chat.id, status_msg, parse_mode="Markdown")

@bot.message_handler(commands=['setoffset'])
def cmd_setoffset(message):
    global TOUCH_OFFSET
    try:
        parts = message.text.split()
        if len(parts) != 2:
            raise ValueError("Debe ingresar un valor, ejemplo: /setoffset 0.30")
        val = float(parts[1])
        TOUCH_OFFSET = val
        bot.send_message(message.chat.id, f"Margen (offset) actualizado a {TOUCH_OFFSET}")
    except Exception as e:
        bot.send_message(message.chat.id, f"Error: {str(e)}")

@bot.message_handler(commands=['reset'])
def cmd_reset(message):
    global TOUCH_OFFSET, EMA_PERIOD
    TOUCH_OFFSET = DEFAULT_OFFSET
    EMA_PERIOD = DEFAULT_EMA
    bot.send_message(message.chat.id, f"Margen y EMA restablecidos a valores por defecto:\nOffset: {TOUCH_OFFSET}\nEMA: {EMA_PERIOD}")

@bot.message_handler(commands=['toggleh4'])
def cmd_toggleh4(message):
    global enabled_timeframes
    tf = "H4"
    if tf in enabled_timeframes:
        del enabled_timeframes[tf]
        bot.send_message(message.chat.id, f"Timeframe {tf} desactivado.")
    else:
        enabled_timeframes[tf] = ALL_TIMEFRAMES[tf]
        bot.send_message(message.chat.id, f"Timeframe {tf} activado.")

@bot.message_handler(commands=['toggle'])
def cmd_toggle_symbol(message):
    global enabled_symbols
    parts = message.text.split()
    if len(parts) != 2:
        bot.send_message(message.chat.id, "Uso: /toggle <símbolo>")
        return
    symbol = parts[1].upper()
    if symbol not in ALL_SYMBOLS:
        bot.send_message(message.chat.id, "Símbolo no reconocido. Usa /list para ver símbolos válidos.")
        return
    if symbol in enabled_symbols:
        enabled_symbols.remove(symbol)
        bot.send_message(message.chat.id, f"Símbolo {symbol} desactivado.")
    else:
        enabled_symbols.append(symbol)
        bot.send_message(message.chat.id, f"Símbolo {symbol} activado.")

@bot.message_handler(commands=['list'])
def cmd_list(message):
    if not enabled_symbols:
        bot.send_message(message.chat.id, "No hay símbolos activos.")
        return
    msg = "📋 *Símbolos Activos:*\n" + "\n".join(f"- {s}" for s in enabled_symbols)
    bot.send_message(message.chat.id, msg, parse_mode="Markdown")

@bot.message_handler(commands=['precio'])
def cmd_precio(message):
    parts = message.text.split()
    if len(parts) != 3:
        bot.send_message(message.chat.id, "Uso: /precio <símbolo> <H1|H4>")
        return
    symbol = parts[1].upper()
    tf = parts[2].upper()
    if symbol not in ALL_SYMBOLS:
        bot.send_message(message.chat.id, "Símbolo no reconocido. Usa /list para ver símbolos válidos.")
        return
    if tf not in ALL_TIMEFRAMES:
        bot.send_message(message.chat.id, "Timeframe no reconocido. Usa H1 o H4.")
        return

    # Obtenemos precios recientes para cálculo EMA
    df = fetch_candles(symbol, ALL_TIMEFRAMES[tf], EMA_PERIOD + 5)
    if df is None or df.empty:
        bot.send_message(message.chat.id, f"No se pudo obtener datos para {symbol} {tf}")
        return

    closes = df['close'].astype(float).tolist()
    ema = calculate_ema(pd.Series(closes), EMA_PERIOD)
    price = closes[-1] if closes else None

    if price is None or ema is None:
        bot.send_message(message.chat.id, "No hay datos suficientes para calcular precio y EMA.")
        return

    msg = (
        f"📈 *Precio y EMA para {symbol} {tf}*\n"
        f"Precio actual: {round(price, 2)}\n"
        f"EMA({EMA_PERIOD}): {round(ema, 2)}"
    )
    bot.send_message(message.chat.id, msg, parse_mode="Markdown")

def fetch_candles(symbol, granularity, count=100):
    url = "wss://ws.binaryws.com/websockets/v3?app_id=1089"
    result = []

    def on_message(ws, message):
        data = json.loads(message)
        if "candles" in data:
            nonlocal result
            result = data["candles"]
            ws.close()

    def on_open(ws):
        payload = {
            "ticks_history": symbol,
            "granularity": granularity,
            "count": count,
            "end": "latest",
            "style": "candles"
        }
        ws.send(json.dumps(payload))

    ws = WebSocketApp(
        url,
        header=[f"Authorization: Bearer {DERIV_API_TOKEN}"],
        on_message=on_message
    )
    ws.on_open = on_open
    ws.run_forever()

    return pd.DataFrame(result) if result else None

# Iniciar threads y bot
threading.Thread(target=start_bot, daemon=True).start()
bot.polling(non_stop=True)