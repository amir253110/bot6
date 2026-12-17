"""🎨 Bot 6 — Rasm studiyasi: 15 ta filtr, bitta xabarda jonli tahrirlash."""

from __future__ import annotations

import asyncio
import io
from collections import defaultdict
from typing import Callable

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    BufferedInputFile, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup,
    InputMediaPhoto, Message,
)
from PIL import Image, ImageEnhance, ImageFilter, ImageOps

from common import main_entry, register_basics, reply_menu, safe_edit, setup_logging, with_loading

log = setup_logging("rasm")
router = Router()

BTN_HOW = "📷 Qanday ishlatiladi?"
MENU = reply_menu([[BTN_HOW]], "Rasm yuboring 📷")
MAX_SIDE = 2048

register_basics(
    router,
    title="🎨 <b>Rasm studiyasi</b>",
    body=(
        "Menga rasm yuboring — men unga <b>15 xil effekt</b> qo'llayman!\n\n"
        "⚫ Oq-qora  🟤 Sepiya  🌫 Xira  ✨ O'tkir\n🎭 Negativ  ✏️ Chizma  🔲 Piksel  🗿 Relyef va boshqalar\n\n"
        "Effektlarni ketma-ket qo'llash mumkin."
    ),
    help_text="📚 Rasm (yoki rasm-fayl) yuboring, so'ng tugmalar orqali effekt tanlang. «↩️ Asl holat» — boshiga qaytadi.",
    kb=MENU,
)


# ───────────── filtrlar ─────────────

def f_gray(im: Image.Image) -> Image.Image:
    return ImageOps.grayscale(im).convert("RGB")


def f_sepia(im: Image.Image) -> Image.Image:
    return ImageOps.colorize(ImageOps.grayscale(im), "#2b1a0a", "#f3deb5").convert("RGB")


def f_blur(im: Image.Image) -> Image.Image:
    return im.filter(ImageFilter.GaussianBlur(max(2, min(im.size) // 150)))


def f_sharp(im: Image.Image) -> Image.Image:
    return im.filter(ImageFilter.UnsharpMask(radius=2, percent=180, threshold=3))


def f_vivid(im: Image.Image) -> Image.Image:
    return ImageEnhance.Color(im).enhance(1.6)


def f_bright(im: Image.Image) -> Image.Image:
    return ImageEnhance.Brightness(im).enhance(1.25)


def f_dark(im: Image.Image) -> Image.Image:
    return ImageEnhance.Brightness(im).enhance(0.75)


def f_invert(im: Image.Image) -> Image.Image:
    return ImageOps.invert(im)


def f_sketch(im: Image.Image) -> Image.Image:
    edges = ImageOps.grayscale(im.filter(ImageFilter.FIND_EDGES))
    return ImageOps.autocontrast(ImageOps.invert(edges)).convert("RGB")


def f_pixel(im: Image.Image) -> Image.Image:
    w, h = im.size
    step = max(4, max(w, h) // 60)
    small = im.resize((max(1, w // step), max(1, h // step)), Image.NEAREST)
    return small.resize((w, h), Image.NEAREST)


def f_emboss(im: Image.Image) -> Image.Image:
    return im.filter(ImageFilter.EMBOSS)


def f_mirror(im: Image.Image) -> Image.Image:
    return ImageOps.mirror(im)


def f_rotate(im: Image.Image) -> Image.Image:
    return im.rotate(-90, expand=True)


def f_frame(im: Image.Image) -> Image.Image:
    return ImageOps.expand(im, border=max(10, min(im.size) // 25), fill="white")


def f_small(im: Image.Image) -> Image.Image:
    out = im.copy()
    out.thumbnail((640, 640))
    return out


FILTERS: list[tuple[str, str, Callable[[Image.Image], Image.Image]]] = [
    ("gray", "⚫ Oq-qora", f_gray), ("sepia", "🟤 Sepiya", f_sepia), ("blur", "🌫 Xira", f_blur),
    ("sharp", "✨ O'tkir", f_sharp), ("vivid", "🌈 Yorqin", f_vivid), ("bright", "☀️ Yorug'", f_bright),
    ("dark", "🌙 Qorong'i", f_dark), ("invert", "🎭 Negativ", f_invert), ("sketch", "✏️ Chizma", f_sketch),
    ("pixel", "🔲 Piksel", f_pixel), ("emboss", "🗿 Relyef", f_emboss), ("mirror", "🪞 Ko'zgu", f_mirror),
    ("rot", "🔄 Burish", f_rotate), ("frame", "🖼 Ramka", f_frame), ("small", "📐 Kichik", f_small),
]
FUNCS = {k: (label, fn) for k, label, fn in FILTERS}

ORIG: dict[int, Image.Image] = {}
CUR: dict[int, Image.Image] = {}
HIST: dict[int, list[str]] = defaultdict(list)


def remember(uid: int, img: Image.Image) -> None:
    ORIG[uid] = img
    CUR[uid] = img
    HIST[uid] = []
    while len(ORIG) > 60:
        old = next(iter(ORIG))
        for d in (ORIG, CUR, HIST):
            d.pop(old, None)


def keyboard() -> InlineKeyboardMarkup:
    rows, row = [], []
    for key, label, _ in FILTERS:
        row.append(InlineKeyboardButton(text=label, callback_data=f"im:{key}"))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([
        InlineKeyboardButton(text="↩️ Asl holat", callback_data="im:reset"),
        InlineKeyboardButton(text="📎 Fayl sifatida", callback_data="im:doc"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def to_jpeg(img: Image.Image, quality: int = 90) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def caption_for(uid: int) -> str:
    hist = HIST[uid]
    if not hist:
        return "🎨 <b>Effekt tanlang</b> 👇"
    return f"🎨 <b>Qo'llanildi:</b> {' → '.join(hist[-6:])}\n\nYana effekt tanlang yoki 📎 fayl sifatida oling."


async def show(msg: Message, img: Image.Image, caption: str) -> None:
    data = to_jpeg(img)
    try:
        await msg.edit_media(
            media=InputMediaPhoto(media=BufferedInputFile(data, "result.jpg"), caption=caption, parse_mode="HTML"),
            reply_markup=keyboard(),
        )
    except TelegramBadRequest:
        try:
            await msg.answer_photo(BufferedInputFile(data, "result.jpg"), caption=caption, reply_markup=keyboard())
        except TelegramBadRequest:
            await msg.answer_document(BufferedInputFile(data, "result.jpg"), caption=caption, reply_markup=keyboard())


# ───────────── rasm qabul qilish ─────────────

async def load_image(bot: Bot, file_obj) -> Image.Image:
    buf = io.BytesIO()
    await bot.download(file_obj, destination=buf)
    buf.seek(0)

    def _open() -> Image.Image:
        im = Image.open(buf)
        im = ImageOps.exif_transpose(im)
        im = im.convert("RGB")
        im.thumbnail((MAX_SIDE, MAX_SIDE))
        return im

    return await asyncio.to_thread(_open)


async def handle_incoming(m: Message, file_obj) -> None:
    status = await m.answer("⠋ <b>Rasm tahlil qilinmoqda</b>")
    try:
        img = await with_loading(status, "Rasm tahlil qilinmoqda", load_image(m.bot, file_obj), min_time=1.0)
    except Exception:
        log.exception("Rasmni o'qib bo'lmadi")
        await safe_edit(status, "⚠️ Rasmni o'qib bo'lmadi. JPG yoki PNG yuboring.")
        return
    uid = m.from_user.id if m.from_user else 0
    remember(uid, img)
    await m.answer_photo(BufferedInputFile(to_jpeg(img), "photo.jpg"), caption=caption_for(uid), reply_markup=keyboard())
    try:
        await status.delete()
    except TelegramBadRequest:
        pass


@router.message(F.photo)
async def on_photo(m: Message, state: FSMContext) -> None:
    await state.clear()
    await handle_incoming(m, m.photo[-1])


@router.message(F.document)
async def on_document(m: Message, state: FSMContext) -> None:
    await state.clear()
    doc = m.document
    if doc is None or not (doc.mime_type or "").startswith("image/"):
        await m.answer("📎 Faqat rasm fayllari qabul qilinadi (JPG, PNG, WEBP).")
        return
    if (doc.file_size or 0) > 15 * 1024 * 1024:
        await m.answer("⚠️ Fayl juda katta (maksimum 15 MB).")
        return
    await handle_incoming(m, doc)


@router.callback_query(F.data.startswith("im:"))
async def on_filter(call: CallbackQuery) -> None:
    msg = call.message
    if not isinstance(msg, Message) or not call.data:
        await call.answer()
        return
    uid = call.from_user.id
    key = call.data.split(":", 1)[1]
    cur = CUR.get(uid)
    if cur is None:
        await call.answer("Avval rasm yuboring 📷", show_alert=True)
        return

    if key == "doc":
        await call.answer("📎 Yuborilmoqda...")
        await msg.answer_document(BufferedInputFile(to_jpeg(cur, 95), "rasm.jpg"), caption="📎 Tayyor rasm")
        return
    if key == "reset":
        await call.answer("↩️ Asl holatga qaytdi")
        CUR[uid] = ORIG[uid]
        HIST[uid] = []
        await show(msg, ORIG[uid], caption_for(uid))
        return
    if key not in FUNCS:
        await call.answer()
        return

    label, fn = FUNCS[key]
    await call.answer(f"{label} qo'llanmoqda...")
    try:
        new = await asyncio.to_thread(fn, cur)
    except Exception:
        log.exception("Filtr xatosi: %s", key)
        await msg.answer("⚠️ Bu effektni qo'llab bo'lmadi.")
        return
    CUR[uid] = new
    HIST[uid].append(label)
    await show(msg, new, caption_for(uid))


@router.message(F.text == BTN_HOW)
async def how_to(m: Message) -> None:
    await m.answer("📷 Menga <b>rasm yuboring</b> (galereyadan yoki fayl sifatida).\nKeyin tugmalar bilan effekt tanlang 🎨")


@router.message(F.text)
async def fallback(m: Message) -> None:
    await m.answer("📷 Menga rasm yuboring, men uni chiroyli qilib beraman!", reply_markup=MENU)


if __name__ == "__main__":
    main_entry(router, "rasm", [
        ("start", "Botni ishga tushirish"), ("menu", "Asosiy menyu"),
        ("help", "Yordam"), ("cancel", "Bekor qilish"),
    ])
