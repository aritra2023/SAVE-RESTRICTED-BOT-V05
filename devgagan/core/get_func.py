# ---------------------------------------------------
# File Name: get_func.py
# Description: A Pyrogram bot for downloading files from Telegram channels or groups
#              and uploading them back to Telegram.
# Author: Gagan
# GitHub: https://github.com/devgaganin/
# Telegram: https://t.me/team_spy_pro
# YouTube: https://youtube.com/@dev_gagan
# Created: 2025-01-11
# Last Modified: 2026-12-18
# Version: 2.0.7
# License: MIT License
# ---------------------------------------------------

import asyncio
import inspect
import os
import re
import time
import gc
from typing import Dict, Set, Optional, Union, Any, Tuple, List
from pathlib import Path
from functools import lru_cache, wraps
from collections import defaultdict
from dataclasses import dataclass, field
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
import aiofiles
import pymongo
from pyrogram import Client, raw, enums
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton, Message, ChatPrivileges
from pyrogram.errors import (
    ChannelBanned,
    ChannelInvalid,
    ChannelPrivate,
    ChatIdInvalid,
    ChatInvalid,
    RPCError,
    PeerIdInvalid,
    FloodWait,
)
from pyrogram.enums import MessageMediaType, ParseMode
from telethon.tl.types import DocumentAttributeVideo
from telethon import events, Button
from devgagan import app, sex as gf
from devgagan.core.func import *
from devgagan.core.mongo import db as odb
from devgagantools import fast_upload
from config import MONGO_DB as MONGODB_CONNECTION_STRING, LOG_GROUP, OWNER_ID, STRING, API_ID, API_HASH

# Import pro userbot if STRING is available
if STRING:
    from devgagan import pro
else:
    pro = None

# Default Filter Settings (All ON by default)
DEFAULT_FILTERS: Dict[str, bool] = {
    "photo": True,
    "video": True,
    "text": True,
    "sticker": True,
    "document": True,
    "audio": True,
    "video_note": True,
    "caption": True,
}

FILTER_LABELS: Dict[str, str] = {
    "photo": "Photo / Image",
    "video": "Video",
    "text": "Text Msg",
    "sticker": "Sticker",
    "document": "Document",
    "audio": "Audio / Voice",
    "video_note": "Video Note",
    "caption": "Caption",
}


# Constants and Configuration
@dataclass
class BotConfig:
    DB_NAME: str = "smart_users"
    COLLECTION_NAME: str = "super_user"
    VIDEO_EXTS: Set[str] = field(default_factory=lambda: {
        'mp4', 'mov', 'avi', 'mkv', 'flv', 'wmv', 'webm', 'mpg', 'mpeg',
        '3gp', 'ts', 'm4v', 'f4v', 'vob'
    })
    DOC_EXTS: Set[str] = field(default_factory=lambda: {
        'pdf', 'docx', 'txt', 'epub', 'docs'
    })
    IMG_EXTS: Set[str] = field(default_factory=lambda: {
        'jpg', 'jpeg', 'png', 'webp'
    })
    AUDIO_EXTS: Set[str] = field(default_factory=lambda: {
        'mp3', 'wav', 'flac', 'aac', 'm4a', 'ogg'
    })
    SIZE_LIMIT: int = 2 * 1024**3  # 2GB
    PART_SIZE: int = int(1.9 * 1024**3)  # 1.9GB for splitting
    SETTINGS_PIC: str = "settings.jpg"


@dataclass
class UserProgress:
    previous_done: int = 0
    previous_time: float = field(default_factory=time.time)


class DatabaseManager:
    """Enhanced database operations with error handling and caching"""
    def __init__(self, connection_string: str, db_name: str, collection_name: str):
        self.client = pymongo.MongoClient(connection_string)
        self.collection = self.client[db_name][collection_name]
        self._cache = {}

    def get_user_data(self, user_id: int, key: str, default=None) -> Any:
        cache_key = f"{user_id}:{key}"
        if cache_key in self._cache:
            return self._cache[cache_key]

        try:
            doc = self.collection.find_one({"_id": user_id})
            value = doc.get(key, default) if doc else default
            self._cache[cache_key] = value
            return value
        except Exception as e:
            print(f"Database read error: {e}")
            return default

    def save_user_data(self, user_id: int, key: str, value: Any) -> bool:
        cache_key = f"{user_id}:{key}"
        try:
            self.collection.update_one(
                {"_id": user_id},
                {"$set": {key: value}},
                upsert=True
            )
            self._cache[cache_key] = value
            return True
        except Exception as e:
            print(f"Database save error for {key}: {e}")
            return False

    def clear_user_cache(self, user_id: int):
        """Clear cache for specific user"""
        keys_to_remove = [key for key in self._cache.keys() if key.startswith(f"{user_id}:")]
        for key in keys_to_remove:
            del self._cache[key]

    def clear_auto_channels(self, user_id: int) -> int:
        """Clear only 30-day auto_channels mapping for this user"""
        removed_count = 0
        try:
            doc = self.collection.find_one({"_id": user_id}, {"auto_channels": 1})
            if doc and isinstance(doc.get("auto_channels"), dict):
                removed_count = len(doc["auto_channels"])
            self.collection.update_one(
                {"_id": user_id},
                {"$unset": {"auto_channels": ""}}
            )
        except Exception as e:
            print(f"Clear auto_channels error: {e}")
        self._cache.pop(f"{user_id}:auto_channels", None)
        return removed_count

    def get_protected_channels(self) -> Set[int]:
        try:
            return {doc["channel_id"] for doc in self.collection.find({"channel_id": {"$exists": True}})}
        except Exception:
            return set()

    def lock_channel(self, channel_id: int) -> bool:
        try:
            self.collection.insert_one({"channel_id": channel_id})
            return True
        except Exception:
            return False

    def reset_user_data(self, user_id: int) -> bool:
        try:
            self.collection.update_one(
                {"_id": user_id},
                {"$unset": {
                    "delete_words": "", "replacement_words": "",
                    "watermark_text": "", "duration_limit": "",
                    "custom_caption": "", "rename_tag": "",
                    "default_copy_pref": "", "manual_chat_id": "",
                    "auto_channels": "", "media_filters": ""
                }}
            )
            self.clear_user_cache(user_id)
            return True
        except Exception as e:
            print(f"Reset error: {e}")
            return False


class MediaProcessor:
    """Advanced media processing and file type detection"""
    def __init__(self, config: BotConfig):
        self.config = config

    def get_file_type(self, filename: str) -> str:
        """Determine file type based on extension"""
        ext = Path(filename).suffix.lower().lstrip('.')
        if ext in self.config.VIDEO_EXTS:
            return 'video'
        elif ext in self.config.IMG_EXTS:
            return 'photo'
        elif ext in self.config.AUDIO_EXTS:
            return 'audio'
        elif ext in self.config.DOC_EXTS:
            return 'document'
        return 'document'

    @staticmethod
    def get_media_info(msg) -> Tuple[Optional[str], Optional[int], str]:
        """Extract filename, file size, and media type from message"""
        if msg.document:
            return msg.document.file_name or "document", msg.document.file_size, "document"
        elif msg.video:
            return msg.video.file_name or "video.mp4", msg.video.file_size, "video"
        elif msg.photo:
            return "photo.jpg", msg.photo.file_size, "photo"
        elif msg.audio:
            return msg.audio.file_name or "audio.mp3", msg.audio.file_size, "audio"
        elif msg.voice:
            return "voice.ogg", getattr(msg.voice, 'file_size', 1), "voice"
        elif msg.video_note:
            return "video_note.mp4", getattr(msg.video_note, 'file_size', 1), "video_note"
        elif msg.sticker:
            return "sticker.webp", getattr(msg.sticker, 'file_size', 1), "sticker"
        return "unknown", 1, "document"


class ProgressManager:
    """Enhanced progress tracking with better formatting"""
    def __init__(self):
        self.user_progress: Dict[int, UserProgress] = defaultdict(UserProgress)

    def calculate_progress(self, done: int, total: int, user_id: int, uploader: str = "SpyLib") -> str:
        user_data = self.user_progress[user_id]
        percent = (done / total) * 100
        progress_bar = "♦" * int(percent // 10) + "◇" * (10 - int(percent // 10))
        done_mb, total_mb = done / (1024**2), total / (1024**2)

        speed = max(0, done - user_data.previous_done)
        elapsed_time = max(0.1, time.time() - user_data.previous_time)
        speed_mbps = (speed * 8) / (1024**2 * elapsed_time) if elapsed_time > 0 else 0
        eta_seconds = ((total - done) / speed) if speed > 0 else 0
        eta_min = eta_seconds / 60

        user_data.previous_done = done
        user_data.previous_time = time.time()

        return (
            f"╭──────────────────╮\n"
            f"│    **__{uploader} ⚡ Uploader__**\n"
            f"├──────────\n"
            f"│ {progress_bar}\n\n"
            f"│ **__Progress:__** {percent:.2f}%\n"
            f"│ **__Done:__** {done_mb:.2f} MB / {total_mb:.2f} MB\n"
            f"│ **__Speed:__** {speed_mbps:.2f} Mbps\n"
            f"│ **__ETA:__** {eta_min:.2f} min\n"
            f"╰──────────────────╯\n\n"
            f"**__Powered by Team SPY__**"
        )


class CaptionFormatter:
    """Advanced caption processing with markdown to HTML conversion"""

    @staticmethod
    async def markdown_to_html(caption: str) -> str:
        """Convert markdown formatting to HTML"""
        if not caption:
            return ""

        replacements = [
            (r"^> (.*)", r"<blockquote>\1</blockquote>"),
            (r"```(.*?)```", r"<pre>\1</pre>"),
            (r"`(.*?)`", r"<code>\1</code>"),
            (r"\*\*(.*?)\*\*", r"<b>\1</b>"),
            (r"\*(.*?)\*", r"<b>\1</b>"),
            (r"__(.*?)__", r"<i>\1</i>"),
            (r"_(.*?)_", r"<i>\1</i>"),
            (r"~~(.*?)~~", r"<s>\1</s>"),
            (r"\|\|(.*?)\|\|", r"<details>\1</details>"),
            (r"\[(.*?)\]\((.*?)\)", r'<a href="\2">\1</a>')
        ]

        result = caption
        for pattern, replacement in replacements:
            result = re.sub(pattern, replacement, result, flags=re.MULTILINE | re.DOTALL)

        return result.strip()


class FileOperations:
    """File operations with enhanced error handling"""
    def __init__(self, config: BotConfig, db: DatabaseManager):
        self.config = config
        self.db = db

    @asynccontextmanager
    async def safe_file_operation(self, file_path: str):
        """Safe file operations with automatic cleanup"""
        try:
            yield file_path
        finally:
            await self._cleanup_file(file_path)

    async def _cleanup_file(self, file_path: str):
        """Safely remove file"""
        if file_path and os.path.exists(file_path):
            try:
                await asyncio.to_thread(os.remove, file_path)
            except Exception as e:
                print(f"Error removing file {file_path}: {e}")

    async def process_filename(self, file_path: str, user_id: int) -> str:
        """Process filename with user preferences"""
        delete_words = set(self.db.get_user_data(user_id, "delete_words", []))
        replacements = self.db.get_user_data(user_id, "replacement_words", {})
        rename_tag = self.db.get_user_data(user_id, "rename_tag", "Team SPY")

        path = Path(file_path)
        name = path.stem
        extension = path.suffix.lstrip('.')

        for word in delete_words:
            name = name.replace(word, "")

        for word, replacement in replacements.items():
            name = name.replace(word, replacement)

        if extension.lower() in self.config.VIDEO_EXTS and extension.lower() not in ['mp4']:
            extension = 'mp4'

        new_name = f"{name.strip()} {rename_tag}.{extension}"
        new_path = path.parent / new_name

        await asyncio.to_thread(os.rename, file_path, new_path)
        return str(new_path)

    async def split_large_file(
        self,
        file_path: str,
        app_client,
        sender: int,
        target_chats: List[Tuple[int, Optional[int]]],
        caption: Optional[str],
        allow_caption: bool = True,
    ):
        """Split large files into smaller parts"""
        if not os.path.exists(file_path):
            await app_client.send_message(sender, "❌ File not found!")
            return

        file_size = os.path.getsize(file_path)
        start_msg = await app_client.send_message(
            sender, f"ℹ️ File size: {file_size / (1024**2):.2f} MB\n🔄 Splitting and uploading..."
        )

        part_number = 0
        base_path = Path(file_path)
        target_chat_id, topic_id = target_chats[0]

        try:
            async with aiofiles.open(file_path, mode="rb") as f:
                while True:
                    chunk = await f.read(self.config.PART_SIZE)
                    if not chunk:
                        break

                    part_file = f"{base_path.stem}.part{str(part_number).zfill(3)}{base_path.suffix}"

                    async with aiofiles.open(part_file, mode="wb") as part_f:
                        await part_f.write(chunk)

                    if allow_caption:
                        part_caption = f"{caption}\n\n**Part: {part_number + 1}**" if caption else f"**Part: {part_number + 1}**"
                    else:
                        part_caption = None

                    edit_msg = await app_client.send_message(target_chat_id, f"⬆️ Uploading part {part_number + 1}...")

                    try:
                        result = await app_client.send_document(
                            target_chat_id,
                            document=part_file,
                            caption=part_caption,
                            reply_to_message_id=topic_id,
                            progress=progress_bar,
                            progress_args=("╭──────────────╮\n│ **__Pyro Uploader__**\n├────────", edit_msg, time.time())
                        )
                        await result.copy(LOG_GROUP)
                        for tgt_id, tgt_topic in target_chats[1:]:
                            try:
                                await result.copy(tgt_id, reply_to_message_id=tgt_topic)
                            except Exception:
                                pass
                        await edit_msg.delete()
                    finally:
                        if os.path.exists(part_file):
                            os.remove(part_file)

                    part_number += 1

        finally:
            await start_msg.delete()
            if os.path.exists(file_path):
                os.remove(file_path)


class SmartTelegramBot:
    """Main bot class with all functionality"""
    def __init__(self):
        self.config = BotConfig()
        self.db = DatabaseManager(MONGODB_CONNECTION_STRING, self.config.DB_NAME, self.config.COLLECTION_NAME)
        self.media_processor = MediaProcessor(self.config)
        self.progress_manager = ProgressManager()
        self.file_ops = FileOperations(self.config, self.db)
        self.caption_formatter = CaptionFormatter()

        # User session management
        self.user_sessions: Dict[int, str] = {}
        self.pending_photos: Set[int] = set()
        self.user_chat_ids: Dict[int, str] = {}
        self.default_copy_prefs: Dict[int, str] = {}
        self.user_rename_prefs: Dict[str, str] = {}
        self.user_caption_prefs: Dict[str, str] = {}
        self.auto_created_cache: Dict[str, Any] = {}
        self.promoted_admins_cache: Set[Tuple[int, int, str]] = set()

        # Pro userbot reference
        self.pro_client = pro
        print(f"Pro client available: {'Yes' if self.pro_client else 'No'}")

    def get_thumbnail_path(self, user_id: int) -> Optional[str]:
        """Get user's custom thumbnail path"""
        thumb_path = f'{user_id}.jpg'
        return thumb_path if os.path.exists(thumb_path) else None

    def get_user_filters(self, user_id: int) -> Dict[str, bool]:
        """Get user's media/message filters (all ON by default)"""
        saved = self.db.get_user_data(user_id, "media_filters", None)
        filters = dict(DEFAULT_FILTERS)
        if isinstance(saved, dict):
            for k in DEFAULT_FILTERS:
                if k in saved:
                    filters[k] = bool(saved[k])
        return filters

    def is_filter_enabled(self, user_id: int, key: str) -> bool:
        """Check whether a specific filter type is enabled"""
        return bool(self.get_user_filters(user_id).get(key, True))

    def toggle_user_filter(self, user_id: int, key: str) -> Tuple[bool, Dict[str, bool]]:
        """Toggle a single filter ON/OFF and persist to MongoDB"""
        filters = self.get_user_filters(user_id)
        new_val = not filters.get(key, True)
        filters[key] = new_val
        self.db.save_user_data(user_id, "media_filters", filters)
        return new_val, filters

    def reset_user_filters(self, user_id: int) -> Dict[str, bool]:
        """Set all filters back to ON"""
        filters = dict(DEFAULT_FILTERS)
        self.db.save_user_data(user_id, "media_filters", filters)
        return filters

    @staticmethod
    def get_filter_key_for_message(msg) -> Optional[str]:
        """Map an incoming Pyrogram message to its filter key"""
        if msg.photo:
            return "photo"
        if msg.video or getattr(msg, "animation", None):
            return "video"
        if msg.sticker:
            return "sticker"
        if msg.audio or msg.voice:
            return "audio"
        if msg.video_note:
            return "video_note"
        if msg.document:
            return "document"
        if msg.media == MessageMediaType.WEB_PAGE_PREVIEW or msg.text:
            return "text"
        return None

    def build_filter_panel(self, user_id: int) -> Tuple[str, list]:
        """Build caption and inline keyboard for Filter menu"""
        f = self.get_user_filters(user_id)
        def _lbl(key: str) -> str:
            return f"{FILTER_LABELS[key]} {'✅' if f[key] else '❌'}"

        buttons = [
            [Button.inline(_lbl("photo"), b'toggle_filter_photo'), Button.inline(_lbl("video"), b'toggle_filter_video')],
            [Button.inline(_lbl("text"), b'toggle_filter_text'), Button.inline(_lbl("sticker"), b'toggle_filter_sticker')],
            [Button.inline(_lbl("document"), b'toggle_filter_document'), Button.inline(_lbl("audio"), b'toggle_filter_audio')],
            [Button.inline(_lbl("video_note"), b'toggle_filter_video_note'), Button.inline(_lbl("caption"), b'toggle_filter_caption')],
            [Button.inline("Reset Filters (All ON)", b'filter_all_on'), Button.inline("⬅️ Back", b'settings_back')],
        ]
        text = (
            "🎛 **Filter Settings**\n\n"
            "Tap any option to turn it **ON (✅)** or **OFF (❌)**:\n"
            "• Turned **OFF** items will be skipped automatically.\n"
            "• Turning **Caption ❌** removes captions from all media."
        )
        return text, buttons

    def clear_channel_cache(self, user_id: int) -> int:
        """Clear 30-day auto-created channel mappings so fresh channels get created"""
        removed = self.db.clear_auto_channels(user_id)
        keys_to_del = [k for k in self.auto_created_cache if k.startswith(f"{user_id}:")]
        for k in keys_to_del:
            del self.auto_created_cache[k]
        self.promoted_admins_cache = {
            item for item in self.promoted_admins_cache if item[0] != user_id
        }
        return removed

    def parse_target_chats(self, target: str) -> List[Tuple[int, Optional[int]]]:
        """Parse chat IDs and topic IDs from target string (comma-separated)"""
        targets = []
        for t in str(target).split(','):
            t = t.strip()
            if not t:
                continue
            if '/' in t:
                parts = t.split('/')
                targets.append((int(parts[0]), int(parts[1])))
            else:
                targets.append((int(t), None))
        return targets if targets else [(int(target), None)]

    def parse_single_username(self, raw_text: str) -> Tuple[Optional[str], Optional[str]]:
        """Parse strictly ONE valid Telegram username (no commas or spaces)"""
        text = (raw_text or "").strip()
        if not text:
            return None, "❌ Send 1 valid `@username`."
        if "," in text or len(text.split()) > 1:
            return None, "❌ Send only **1** `@username` at a time (no commas or spaces)."

        cleaned = re.sub(r'^(https?://)?(t\.me|telegram\.me)/', '', text, flags=re.IGNORECASE)
        cleaned = cleaned.split('?', 1)[0].strip().strip('/')
        cleaned = cleaned.lstrip('@').strip().lower()

        if not re.match(r'^[a-z][a-z0-9_]{3,31}$', cleaned):
            return None, "❌ Invalid `@username`. Send a valid Telegram `@username` only."
        return cleaned, None

    def get_saved_admins(self, user_id: int) -> List[str]:
        """Read fresh shared admin usernames from MongoDB (global_admins first so all accounts stay synced)"""
        raw_list = None
        try:
            gdoc = self.db.collection.find_one({"_id": "global_admins"})
            if gdoc and "admin_ids" in gdoc and gdoc["admin_ids"] is not None:
                raw_list = gdoc["admin_ids"]
            else:
                doc = self.db.collection.find_one({"_id": user_id})
                if doc and doc.get("admin_ids"):
                    raw_list = doc["admin_ids"]
                    self.db.collection.update_one(
                        {"_id": "global_admins"},
                        {"$set": {"admin_ids": raw_list}},
                        upsert=True
                    )
        except Exception as e:
            print(f"[ADMIN] DB read error for {user_id}: {e}")
            raw_list = self.db.get_user_data(user_id, "admin_ids", []) or []

        admins = []
        seen = set()
        for item in (raw_list or []):
            if isinstance(item, str):
                cleaned = item.lstrip('@').strip().lower()
                if re.match(r'^[a-z][a-z0-9_]{3,31}$', cleaned) and cleaned not in seen:
                    seen.add(cleaned)
                    admins.append(cleaned)
        return admins

    def save_admins(self, user_id: int, admins: List[str]):
        """Save admin usernames to global_admins and user doc, clearing promotion cache"""
        try:
            self.db.collection.update_one(
                {"_id": "global_admins"},
                {"$set": {"admin_ids": admins}},
                upsert=True
            )
        except Exception as e:
            print(f"[ADMIN] Global save warning: {e}")
        self.db.save_user_data(user_id, "admin_ids", admins)
        self.promoted_admins_cache.clear()

    @staticmethod
    def _to_input_channel(peer: Any) -> Any:
        if isinstance(peer, raw.types.InputChannel):
            return peer
        if isinstance(peer, raw.types.InputPeerChannel):
            return raw.types.InputChannel(channel_id=peer.channel_id, access_hash=peer.access_hash)
        return None

    @staticmethod
    def _to_input_user(peer: Any) -> Any:
        if isinstance(peer, raw.types.InputUser):
            return peer
        if isinstance(peer, raw.types.InputPeerUser):
            return raw.types.InputUser(user_id=peer.user_id, access_hash=peer.access_hash)
        return None

    def _build_raw_admin_rights_tiers(self, is_channel: bool, allow_no_add_admins: bool = False) -> List[Any]:
        """Build ordered raw ChatAdminRights tiers covering 100% of Telegram Layer 220 permissions"""
        sig_params = set(inspect.signature(raw.types.ChatAdminRights.__init__).parameters.keys()) - {"self"}
        base = {
            "change_info": True,
            "post_messages": True if is_channel else False,
            "edit_messages": True if is_channel else False,
            "delete_messages": True,
            "ban_users": True,
            "invite_users": True,
            "pin_messages": False if is_channel else True,
            "add_admins": True,
            "anonymous": False,
            "manage_call": True,
            "other": True,
        }
        stories = {
            "post_stories": True,
            "edit_stories": True,
            "delete_stories": True,
        }
        extra_topics = {"manage_topics": True} if not is_channel else {}
        extra_dm = {"manage_direct_messages": True} if is_channel else {}
        extra_ranks = {k: True for k in ("manage_ranks", "manage_tags") if k in sig_params} if not is_channel else {}

        tier_dicts = [
            {**base, **stories, **extra_topics, **extra_dm, **extra_ranks},
            {**base, **stories, **extra_topics, **extra_dm},
            {**base, **stories, **extra_topics},
            {**base, **stories},
            {**base},
            {k: v for k, v in base.items() if k != "manage_call"},
            {k: v for k, v in base.items() if k not in ("manage_call", "ban_users")},
        ]
        if allow_no_add_admins:
            no_add = {**base, "add_admins": False}
            tier_dicts.extend([
                {**no_add, **stories, **extra_topics, **extra_dm},
                {**no_add, **stories},
                {**no_add},
            ])

        tiers = []
        seen_keys = set()
        for td in tier_dicts:
            filtered = {k: v for k, v in td.items() if k in sig_params}
            key = tuple(sorted(filtered.items()))
            if key not in seen_keys:
                seen_keys.add(key)
                tiers.append(raw.types.ChatAdminRights(**filtered))
        return tiers

    async def _safe_invite_user(self, client: Any, input_channel: Any, input_user: Any, chat_id: int, target: Union[int, str]) -> Tuple[bool, Optional[str]]:
        """Invite/add single user to channel or supergroup with FloodWait retry and missing_invitees check"""
        for _ in range(3):
            try:
                if input_channel and input_user:
                    res = await client.invoke(
                        raw.functions.channels.InviteToChannel(
                            channel=input_channel,
                            users=[input_user]
                        )
                    )
                    missing = getattr(res, "missing_invitees", None)
                    if missing:
                        print(f"[ADMIN] Missing invitees ({target} -> {chat_id}): {missing}")
                        return False, "USER_PRIVACY_RESTRICTED (invite blocked by user's privacy settings)"
                else:
                    await client.add_chat_members(chat_id, target)
                await asyncio.sleep(1.5)
                return True, None
            except FloodWait as fw:
                print(f"[ADMIN] Invite FloodWait {fw.value}s for {target} in {chat_id}")
                if fw.value <= 60:
                    await asyncio.sleep(fw.value + 1)
                else:
                    return False, f"FloodWait({fw.value}s)"
            except Exception as e:
                err_str = str(e)
                err_up = err_str.upper()
                if "ALREADY" in err_up:
                    return True, None
                print(f"[ADMIN] Invite note ({target} -> {chat_id}): {err_str}")
                return False, err_str
        return False, "Invite failed after retries"

    async def _promote_with_all_rights(
        self,
        client: Any,
        chat_id: int,
        target: Union[int, str],
        is_channel: bool,
        is_bot: bool = False,
        user_peer: Any = None,
        chat_peer: Any = None,
    ) -> Tuple[bool, Optional[str]]:
        """Add (if needed) and promote user/bot with 100% of Telegram admin rights"""
        if chat_peer is None:
            try:
                chat_peer = await client.resolve_peer(chat_id)
            except Exception as e:
                return False, f"Chat resolve failed: {e}"

        if user_peer is None:
            for _ in range(3):
                try:
                    user_peer = await client.resolve_peer(target)
                    break
                except FloodWait as fw:
                    await asyncio.sleep(fw.value + 1)
                except Exception as e:
                    return False, f"User resolve failed: {e}"

        input_channel = self._to_input_channel(chat_peer)
        input_user = self._to_input_user(user_peer)

        if input_user is None:
            return False, "Target is not a valid user account"

        invite_err = None
        if not (is_bot and is_channel):
            _, invite_err = await self._safe_invite_user(client, input_channel, input_user, chat_id, target)

        if input_channel is None:
            try:
                await client.promote_chat_member(
                    chat_id,
                    target,
                    privileges=ChatPrivileges(
                        can_manage_chat=True,
                        can_change_info=True,
                        can_delete_messages=True,
                        can_invite_users=True,
                        can_restrict_members=True,
                        can_pin_messages=True,
                        can_promote_members=True,
                        can_manage_video_chats=True,
                    ),
                )
                return True, None
            except Exception as e:
                return False, str(e)

        tiers = self._build_raw_admin_rights_tiers(is_channel)
        retried_invite = False
        last_err = None

        for rights in tiers:
            attempts = 0
            while attempts < 3:
                attempts += 1
                try:
                    await client.invoke(
                        raw.functions.channels.EditAdmin(
                            channel=input_channel,
                            user_id=input_user,
                            admin_rights=rights,
                            rank=""
                        )
                    )
                    return True, None
                except FloodWait as fw:
                    print(f"[ADMIN] EditAdmin FloodWait {fw.value}s for {target} in {chat_id}")
                    await asyncio.sleep(fw.value + 1)
                except Exception as e:
                    last_err = str(e)
                    err_up = last_err.upper()
                    if any(k in err_up for k in ("USER_NOT_PARTICIPANT", "CHAT_ADMIN_INVITE_REQUIRED")) and not retried_invite:
                        retried_invite = True
                        await self._safe_invite_user(client, input_channel, input_user, chat_id, target)
                        await asyncio.sleep(2.0)
                        continue
                    if any(code in err_up for code in (
                        "USER_PRIVACY_RESTRICTED",
                        "USER_NOT_MUTUAL_CONTACT",
                        "USERNAME_NOT_OCCUPIED",
                        "USERNAME_INVALID",
                        "CHAT_ADMIN_REQUIRED",
                        "USER_CHANNELS_TOO_MUCH",
                        "PEER_ID_INVALID",
                        "USER_ID_INVALID",
                        "USER_BANNED_IN_CHANNEL",
                        "ADMINS_TOO_MUCH",
                        "BOTS_TOO_MUCH",
                        "CHAT_ADMIN_INVITE_REQUIRED",
                    )):
                        return False, last_err
                    print(f"[ADMIN] Tier rejected for {target} in {chat_id}: {last_err}")
                    break

        return False, (last_err or invite_err or "Promotion failed")

    async def _raw_edit_admin(
        self,
        client: Any,
        chat_id: int,
        target: Union[int, str],
        target_peer: Any,
        is_channel: bool,
        label: str,
        chat_peer: Any = None,
    ) -> Tuple[bool, Optional[str], bool]:
        """Promote using full Layer 220 raw ChatAdminRights. Returns (ok, err, hit_limit)."""
        if chat_peer is None:
            try:
                chat_peer = await client.resolve_peer(chat_id)
            except Exception as e:
                return False, f"Chat resolve failed: {e}", False
        input_channel = self._to_input_channel(chat_peer)

        if target_peer is None:
            if label == "bot" and isinstance(target, int):
                try:
                    await client.get_chat_member(chat_id, target)
                except Exception:
                    pass
            try:
                target_peer = await client.resolve_peer(target)
            except Exception as e:
                return False, f"User resolve failed: {e}", False

        input_user = self._to_input_user(target_peer)
        if input_channel is None or input_user is None:
            return False, "Invalid channel/user peer", False

        tiers = self._build_raw_admin_rights_tiers(is_channel, allow_no_add_admins=(label == "bot"))
        last_err = None
        for rights in tiers:
            for _ in range(2):
                try:
                    await client.invoke(
                        raw.functions.channels.EditAdmin(
                            channel=input_channel,
                            user_id=input_user,
                            admin_rights=rights,
                            rank=""
                        )
                    )
                    return True, None, False
                except FloodWait as fw:
                    print(f"[ADMIN] EditAdmin FloodWait {fw.value}s ({label}) for {target} in {chat_id}")
                    if fw.value <= 60:
                        await asyncio.sleep(fw.value + 1)
                        continue
                    return False, f"FloodWait({fw.value}s)", True
                except Exception as e:
                    last_err = str(e)
                    err_up = last_err.upper()
                    if "PEER_FLOOD" in err_up:
                        return False, last_err, True
                    if any(code in err_up for code in (
                        "USER_NOT_PARTICIPANT",
                        "USER_PRIVACY_RESTRICTED",
                        "USER_NOT_MUTUAL_CONTACT",
                        "CHAT_ADMIN_REQUIRED",
                        "CHAT_ADMIN_INVITE_REQUIRED",
                        "USER_CHANNELS_TOO_MUCH",
                        "USER_BANNED_IN_CHANNEL",
                        "ADMINS_TOO_MUCH",
                        "PEER_ID_INVALID",
                        "USER_ID_INVALID",
                    )):
                        return False, last_err, False
                    print(f"[ADMIN] Tier rejected ({label}) for {target} in {chat_id}: {last_err}")
                    break
        return False, last_err or "EditAdmin failed", False

    async def _get_current_admin_ids(self, client: Any, chat_id: int) -> Optional[Set[int]]:
        """Fetch current administrator user IDs to verify promotions really took effect"""
        for cli in (client, app):
            if not cli:
                continue
            try:
                ids: Set[int] = set()
                async for m in cli.get_chat_members(chat_id, filter=enums.ChatMembersFilter.ADMINISTRATORS):
                    if m.user:
                        ids.add(m.user.id)
                return ids
            except Exception:
                continue
        return None

    async def _promote_one_verified(
        self,
        active_client: Any,
        chat_id: int,
        uname: str,
        u_peer: Any,
        chat_peer: Any,
        input_channel: Any,
        is_channel: bool,
    ) -> Tuple[bool, Optional[str]]:
        """Promote a single user with automatic USER_NOT_PARTICIPANT retry and bot fallback"""
        uid = getattr(u_peer, "user_id", None)
        ok = False
        last_err = None

        if chat_peer is not None:
            ok, last_err, hit_limit = await self._raw_edit_admin(
                active_client, chat_id, uid, u_peer, is_channel, "userbot", chat_peer=chat_peer
            )

            if not ok and last_err and any(k in last_err.upper() for k in ("USER_NOT_PARTICIPANT", "CHAT_ADMIN_INVITE_REQUIRED")):
                print(f"[ADMIN] Propagation retry for @{uname} in {chat_id}: {last_err}")
                iu = self._to_input_user(u_peer)
                if input_channel is not None and iu is not None:
                    await self._safe_invite_user(active_client, input_channel, iu, chat_id, uname)
                await asyncio.sleep(2.5)
                ok, last_err, hit_limit = await self._raw_edit_admin(
                    active_client, chat_id, uid, u_peer, is_channel, "userbot-retry", chat_peer=chat_peer
                )

            if not ok and (hit_limit or (last_err and "PRIVACY" not in last_err.upper() and "BANNED" not in last_err.upper())):
                print(f"[ADMIN] Falling back to main bot for @{uname} ({uid}) in {chat_id}")
                bot_ok, bot_err, _ = await self._raw_edit_admin(
                    app, chat_id, uid if uid else uname, None, is_channel, "bot"
                )
                if bot_ok:
                    ok, last_err = True, None
                elif bot_err:
                    last_err = f"{last_err} | bot: {bot_err}"
        else:
            ok, last_err, _ = await self._raw_edit_admin(
                app, chat_id, uid if uid else uname, None, is_channel, "bot"
            )

        return ok, last_err

    async def _promote_custom_admins(self, sender: int, chat_ids: List[int], client_to_use: Any = None, force_type: Optional[str] = None, notify_errors: bool = True) -> List[str]:
        """Anti-flood admin sync with post-promotion verification and auto-retry"""
        admin_usernames = self.get_saved_admins(sender)
        print(f"[ADMIN] Triggered | sender={sender} | chats={chat_ids} | admins={admin_usernames} | force_type={force_type}")
        if not admin_usernames or not chat_ids:
            return []

        pending_pairs = [
            (cid, uname)
            for cid in chat_ids
            for uname in admin_usernames
            if (sender, cid, uname) not in self.promoted_admins_cache
        ]
        if not pending_pairs:
            print(f"[ADMIN] All already cached for sender={sender} chats={chat_ids}")
            return []

        temp_client = None
        active_client = None
        if client_to_use and hasattr(client_to_use, "invoke"):
            active_client = client_to_use
        else:
            user_data = await odb.get_data(sender)
            session_string = user_data.get("session") if user_data else None
            if session_string:
                temp_client = Client(f"admin_promo_{sender}", session_string=session_string, api_id=API_ID, api_hash=API_HASH, in_memory=True)
                try:
                    await temp_client.start()
                    active_client = temp_client
                except Exception as e:
                    print(f"[ADMIN] Temp client start error: {e}")

        if not active_client:
            print(f"[ADMIN] No active_client available for sender={sender}")
            return []

        errors: List[str] = []
        me_id = None
        me_username = ""
        resolved_peers: Dict[str, Any] = {}
        resolve_errors: Dict[str, str] = {}
        selfjoin_clients: Dict[str, Any] = {}
        dialogs_loaded = False

        try:
            try:
                me = await active_client.get_me()
                me_id = me.id
                me_username = (me.username or "").lower()
                print(f"[ADMIN] Using userbot @{me_username} ({me_id})")
            except Exception as me_e:
                print(f"[ADMIN] get_me warning: {me_e}")

            unique_needed = list({uname for _, uname in pending_pairs if uname != me_username})
            for uname in unique_needed:
                for _ in range(2):
                    try:
                        u_peer = await active_client.resolve_peer(uname)
                        resolved_peers[uname] = u_peer
                        print(f"[ADMIN] Resolved @{uname} -> {getattr(u_peer, 'user_id', u_peer)}")
                        await asyncio.sleep(0.5)
                        break
                    except FloodWait as fw:
                        print(f"[ADMIN] Resolve FloodWait {fw.value}s for @{uname}")
                        if fw.value <= 60:
                            await asyncio.sleep(fw.value + 1)
                        else:
                            resolve_errors[uname] = f"FloodWait({fw.value}s)"
                            break
                    except Exception as e:
                        resolve_errors[uname] = str(e)
                        print(f"[ADMIN] Resolve FAILED @{uname}: {e}")
                        break

            for uname, u_peer in resolved_peers.items():
                uid = getattr(u_peer, "user_id", None)
                if not uid or uid == me_id:
                    continue
                try:
                    u_data = await odb.get_data(uid)
                    u_sess = u_data.get("session") if u_data else None
                    if u_sess:
                        sj = Client(f"selfjoin_{uid}", session_string=u_sess, api_id=API_ID, api_hash=API_HASH, in_memory=True)
                        await sj.start()
                        selfjoin_clients[uname] = sj
                        print(f"[ADMIN] Self-join ready for @{uname} ({uid})")
                except Exception as sj_e:
                    print(f"[ADMIN] Self-join skipped for @{uname}: {sj_e}")

            permanent_codes = (
                "USER_PRIVACY_RESTRICTED",
                "USER_NOT_MUTUAL_CONTACT",
                "USERNAME_NOT_OCCUPIED",
                "USERNAME_INVALID",
                "CHAT_ADMIN_REQUIRED",
                "USER_CHANNELS_TOO_MUCH",
                "USER_BANNED_IN_CHANNEL",
            )

            for chat_idx, cid in enumerate(chat_ids):
                if chat_idx > 0:
                    await asyncio.sleep(2.5)

                chat_admins_needed = [
                    uname for uname in admin_usernames
                    if (sender, cid, uname) not in self.promoted_admins_cache
                ]
                if not chat_admins_needed:
                    continue

                chat_peer = None
                try:
                    chat_peer = await active_client.resolve_peer(cid)
                except Exception:
                    if not dialogs_loaded:
                        dialogs_loaded = True
                        try:
                            async for _ in active_client.get_dialogs(limit=200):
                                pass
                        except Exception:
                            pass
                    try:
                        chat_peer = await active_client.resolve_peer(cid)
                    except Exception as cp_e:
                        print(f"[ADMIN] Could not resolve chat_peer for {cid}: {cp_e}")

                if force_type in ('C', 'G'):
                    is_channel = (force_type == 'C')
                else:
                    is_channel = True
                    try:
                        chat_obj = await active_client.get_chat(cid)
                        is_channel = (getattr(chat_obj, "type", None) == enums.ChatType.CHANNEL)
                    except Exception:
                        pass

                valid_targets = []
                for uname in chat_admins_needed:
                    if uname == me_username:
                        self.promoted_admins_cache.add((sender, cid, uname))
                        continue
                    u_peer = resolved_peers.get(uname)
                    if u_peer is None:
                        err = resolve_errors.get(uname, "Username not found")
                        errors.append(f"`@{uname}` in `{cid}`: {err}")
                        self.promoted_admins_cache.add((sender, cid, uname))
                        continue
                    if getattr(u_peer, "user_id", None) == me_id:
                        self.promoted_admins_cache.add((sender, cid, uname))
                        continue
                    valid_targets.append(uname)

                if not valid_targets:
                    continue

                joined_set = set()
                invite_link_str = None
                if any(u in selfjoin_clients for u in valid_targets):
                    try:
                        link_obj = await active_client.create_chat_invite_link(cid)
                        invite_link_str = link_obj.invite_link
                    except FloodWait as fw:
                        print(f"[ADMIN] Invite link FloodWait {fw.value}s for {cid}")
                        if fw.value <= 60:
                            await asyncio.sleep(fw.value + 1)
                            try:
                                invite_link_str = (await active_client.create_chat_invite_link(cid)).invite_link
                            except Exception as le2:
                                print(f"[ADMIN] Invite link retry failed for {cid}: {le2}")
                    except Exception as le:
                        print(f"[ADMIN] Invite link failed for {cid}: {le}")

                    if invite_link_str:
                        for uname in valid_targets:
                            if uname not in selfjoin_clients:
                                continue
                            sj = selfjoin_clients[uname]
                            for _ in range(2):
                                try:
                                    await sj.join_chat(invite_link_str)
                                    joined_set.add(uname)
                                    print(f"[ADMIN] SELF-JOIN OK @{uname} in {cid}")
                                    await asyncio.sleep(0.8)
                                    break
                                except FloodWait as fw:
                                    print(f"[ADMIN] SELF-JOIN FloodWait {fw.value}s @{uname} in {cid}")
                                    if fw.value <= 60:
                                        await asyncio.sleep(fw.value + 1)
                                    else:
                                        break
                                except Exception as je:
                                    if "ALREADY" in str(je).upper():
                                        joined_set.add(uname)
                                        print(f"[ADMIN] SELF-JOIN ALREADY @{uname} in {cid}")
                                    else:
                                        print(f"[ADMIN] SELF-JOIN FAIL @{uname} in {cid}: {je}")
                                    break
                        try:
                            await active_client.revoke_chat_invite_link(cid, invite_link_str)
                        except Exception:
                            pass

                manual_unames = [u for u in valid_targets if u not in joined_set]
                missing_uid_set = set()
                input_channel = self._to_input_channel(chat_peer)
                if manual_unames and input_channel is not None:
                    input_users = []
                    for u in manual_unames:
                        iu = self._to_input_user(resolved_peers[u])
                        if iu is not None:
                            input_users.append((u, iu))
                    if input_users:
                        batch_ok = False
                        for _ in range(2):
                            try:
                                res = await active_client.invoke(
                                    raw.functions.channels.InviteToChannel(
                                        channel=input_channel,
                                        users=[iu for _, iu in input_users]
                                    )
                                )
                                missing_list = getattr(res, "missing_invitees", None) or []
                                missing_uid_set = {getattr(m, "user_id", None) for m in missing_list}
                                print(f"[ADMIN] BATCH INVITE OK in {cid} | sent={[u for u, _ in input_users]} | missing_uids={missing_uid_set}")
                                batch_ok = True
                                break
                            except FloodWait as fw:
                                print(f"[ADMIN] BATCH INVITE FloodWait {fw.value}s in {cid}")
                                if fw.value <= 60:
                                    await asyncio.sleep(fw.value + 1)
                                else:
                                    break
                            except Exception as be:
                                print(f"[ADMIN] BATCH INVITE FAIL in {cid}: {be}")
                                break

                        if not batch_ok:
                            for u, iu in input_users:
                                for _ in range(2):
                                    try:
                                        r_one = await active_client.invoke(
                                            raw.functions.channels.InviteToChannel(
                                                channel=input_channel,
                                                users=[iu]
                                            )
                                        )
                                        if getattr(r_one, "missing_invitees", None):
                                            missing_uid_set.add(iu.user_id)
                                            print(f"[ADMIN] SINGLE INVITE MISSING @{u} in {cid}")
                                        else:
                                            print(f"[ADMIN] SINGLE INVITE OK @{u} in {cid}")
                                        await asyncio.sleep(1.2)
                                        break
                                    except FloodWait as fw:
                                        print(f"[ADMIN] SINGLE INVITE FloodWait {fw.value}s @{u} in {cid}")
                                        if fw.value <= 60:
                                            await asyncio.sleep(fw.value + 1)
                                        else:
                                            break
                                    except Exception as ie:
                                        ie_up = str(ie).upper()
                                        if "PRIVACY" in ie_up or "NOT_MUTUAL_CONTACT" in ie_up:
                                            missing_uid_set.add(iu.user_id)
                                        if "ALREADY" not in ie_up:
                                            print(f"[ADMIN] SINGLE INVITE FAIL @{u} in {cid}: {ie}")
                                        break

                await asyncio.sleep(2.0)

                pass_results: Dict[str, Tuple[bool, Optional[str]]] = {}
                for uname in valid_targets:
                    u_peer = resolved_peers[uname]
                    ok, last_err = await self._promote_one_verified(
                        active_client, cid, uname, u_peer, chat_peer, input_channel, is_channel
                    )
                    pass_results[uname] = (ok, last_err)
                    if ok:
                        print(f"[ADMIN] PROMOTE OK @{uname} in {cid} (is_channel={is_channel})")
                        await asyncio.sleep(1.0)
                    else:
                        print(f"[ADMIN] PROMOTE PASS1 FAIL @{uname} in {cid}: {last_err}")

                await asyncio.sleep(1.5)
                current_admin_ids = await self._get_current_admin_ids(active_client, cid)

                for uname in valid_targets:
                    u_peer = resolved_peers[uname]
                    uid = getattr(u_peer, "user_id", None)
                    ok, last_err = pass_results.get(uname, (False, None))

                    verified_admin = (current_admin_ids is not None and uid in current_admin_ids)
                    needs_rescue = (not verified_admin) if current_admin_ids is not None else (not ok)

                    if needs_rescue and uid not in missing_uid_set and not any(c in (last_err or "").upper() for c in permanent_codes):
                        print(f"[ADMIN] VERIFY RESCUE @{uname} in {cid} (pass1_ok={ok}, err={last_err})")
                        await asyncio.sleep(2.5)
                        ok2, err2 = await self._promote_one_verified(
                            active_client, cid, uname, u_peer, chat_peer, input_channel, is_channel
                        )
                        if ok2:
                            ok, last_err = True, None
                            verified_admin = True
                            print(f"[ADMIN] VERIFY RESCUE OK @{uname} in {cid}")
                        else:
                            ok, last_err = False, err2
                            print(f"[ADMIN] VERIFY RESCUE FAIL @{uname} in {cid}: {err2}")

                    if verified_admin or (current_admin_ids is None and ok):
                        self.promoted_admins_cache.add((sender, cid, uname))
                    else:
                        if uid in missing_uid_set:
                            last_err = f"USER_PRIVACY_RESTRICTED (invite blocked) | {last_err}"
                        err_up = (last_err or "").upper()
                        if any(code in err_up for code in permanent_codes):
                            self.promoted_admins_cache.add((sender, cid, uname))
                        errors.append(f"`@{uname}` in `{cid}`: {last_err or 'Not in admin list'}")
                        print(f"[ADMIN] FINAL FAIL @{uname} in {cid}: {last_err}")

            if errors and notify_errors:
                err_text = "\n".join(f"• {e}" for e in errors[:10])
                msg_text = f"⚠️ **Failed to promote:**\n{err_text}"
                try:
                    await app.send_message(sender, msg_text)
                except Exception:
                    try:
                        if gf:
                            await gf.send_message(sender, msg_text)
                    except Exception:
                        pass
        finally:
            for sj in selfjoin_clients.values():
                try:
                    if sj.is_connected:
                        await sj.stop()
                except Exception:
                    pass
            if temp_client and temp_client.is_connected:
                await temp_client.stop()

        return errors

    async def _ensure_bot_knows_chats(self, chat_ids: List[int], user_client: Any = None):
        """Force Pyrogram (app) and Telethon (gf) to cache the chat peers to prevent PEER_ID_INVALID"""
        bot_info = await app.get_me()
        bot_username = bot_info.username
        for cid in chat_ids:
            try:
                await app.get_chat(cid)
            except Exception:
                if user_client:
                    try:
                        temp_msg = await user_client.send_message(cid, f"@{bot_username}")
                        await asyncio.sleep(4)
                        try:
                            await app.get_chat(cid)
                        except Exception as e:
                            print(f"Pyrogram still didn't cache {cid} after ping: {e}")
                        try:
                            await app.delete_messages(cid, temp_msg.id)
                        except Exception:
                            await user_client.delete_messages(cid, temp_msg.id)
                    except Exception as e:
                        print(f"Peer sync warning for {cid}: {e}")
            if gf:
                try:
                    await gf.get_entity(cid)
                except Exception:
                    pass

    async def resolve_target_chats(self, sender: int, source_chat_id: Any, source_title: str, userbot: Any = None) -> List[Tuple[int, Optional[int]]]:
        """Check last 30 days history for this source channel, else auto-create new ones"""
        # 1. Check manual target
        manual_target = self.user_chat_ids.get(sender) or self.db.get_user_data(sender, "manual_chat_id", None)
        if manual_target:
            parsed = self.parse_target_chats(manual_target)
            target_ids = [x[0] for x in parsed]
            print(f"[ADMIN] resolve_target_chats | sender={sender} | mode=manual | targets={target_ids}")
            await self._ensure_bot_knows_chats(target_ids, userbot)
            await self._promote_custom_admins(sender, target_ids, userbot)
            return parsed

        # 2. Get default copy preference (Defaults to '1C')
        copy_pref = self.default_copy_prefs.get(sender) or self.db.get_user_data(sender, "default_copy_pref", "1C")
        match = re.match(r"^(\d+)([GCgc])$", str(copy_pref).strip())
        if not match:
            count, type_char = 1, 'C'
        else:
            count = min(int(match.group(1)), 10)
            type_char = match.group(2).upper()

        # 3. Check Database for existing channels created within last 30 days for this source channel
        auto_channels_db = dict(self.db.get_user_data(sender, "auto_channels", {}) or {})
        source_key = str(source_chat_id)

        now = datetime.utcnow()
        if source_key in auto_channels_db:
            record = auto_channels_db[source_key]
            created_at = datetime.fromisoformat(record["created_at"])
            if (now - created_at) < timedelta(days=30) and record.get("pref") == f"{count}{type_char}":
                existing_ids = [int(cid) for cid in record["chat_ids"]]
                print(f"[ADMIN] resolve_target_chats | sender={sender} | mode=cached | targets={existing_ids}")
                await self._ensure_bot_knows_chats(existing_ids, userbot)
                await self._promote_custom_admins(sender, existing_ids, userbot, force_type=type_char)
                return [(cid, None) for cid in existing_ids]

        # 4. If not found or expired, create new channels/groups via userbot
        temp_client = None
        client_to_use = None

        if userbot and hasattr(userbot, "create_channel"):
            client_to_use = userbot
        else:
            user_data = await odb.get_data(sender)
            session_string = user_data.get("session") if user_data else None
            if session_string:
                temp_client = Client(f"auto_create_{sender}", session_string=session_string, api_id=API_ID, api_hash=API_HASH, in_memory=True)
                try:
                    await temp_client.start()
                    client_to_use = temp_client
                except Exception as e:
                    print(f"Temp client start error: {e}")

        if not client_to_use:
            return [(sender, None)]

        created_targets = []
        status_msg = None
        try:
            bot_info = await app.get_me()
            bot_username = bot_info.username
            base_title = source_title.strip() if source_title else "Channel"

            status_msg = await app.send_message(
                sender,
                f"⚙️ Creating {count} {'group(s)' if type_char == 'G' else 'channel(s)'}..."
            )

            bot_peer = None
            try:
                bot_peer = await client_to_use.resolve_peer(bot_username)
            except Exception:
                pass

            for i in range(1, count + 1):
                new_title = f"{base_title} Copy {i}"
                chat = None
                for _ in range(3):
                    try:
                        if type_char == 'C':
                            chat = await client_to_use.create_channel(new_title, f"Auto copied from {base_title}")
                        else:
                            chat = await client_to_use.create_supergroup(new_title, f"Auto copied from {base_title}")
                        break
                    except FloodWait as fw:
                        await asyncio.sleep(fw.value + 1)
                if not chat:
                    continue

                new_chat_id = chat.id
                created_targets.append((new_chat_id, None))
                await asyncio.sleep(1.5)

                ok_bot, bot_err = await self._promote_with_all_rights(
                    client_to_use,
                    new_chat_id,
                    bot_username,
                    type_char == 'C',
                    is_bot=True,
                    user_peer=bot_peer,
                )
                if not ok_bot:
                    print(f"[ADMIN] Bot promote failed in {new_chat_id}: {bot_err}")

                try:
                    init_msg = await client_to_use.send_message(new_chat_id, f"@{bot_username}")
                    await asyncio.sleep(3)

                    try:
                        await app.get_chat(new_chat_id)
                    except Exception as catch_e:
                        print(f"Could not force cache immediately: {catch_e}")

                    if gf:
                        try:
                            await gf.get_entity(new_chat_id)
                        except Exception:
                            pass

                    try:
                        await app.delete_messages(new_chat_id, init_msg.id)
                    except Exception:
                        await client_to_use.delete_messages(new_chat_id, init_msg.id)
                except Exception as e:
                    print(f"Peer cache handshake error for {new_chat_id}: {e}")

            if created_targets:
                new_ids = [x[0] for x in created_targets]
                print(f"[ADMIN] resolve_target_chats | sender={sender} | mode=new | targets={new_ids}")
                await self._promote_custom_admins(
                    sender,
                    new_ids,
                    client_to_use,
                    force_type=type_char
                )

                chat_ids_str_list = [str(x[0]) for x in created_targets]
                auto_channels_db[source_key] = {
                    "chat_ids": chat_ids_str_list,
                    "created_at": now.isoformat(),
                    "pref": f"{count}{type_char}"
                }
                self.db.save_user_data(sender, "auto_channels", auto_channels_db)

                await status_msg.edit(f"✅ Created ({len(created_targets)}). Forwarding...")
                await asyncio.sleep(2)
                await status_msg.delete()
                return created_targets

        except Exception as e:
            print(f"Auto create error: {e}")
            if status_msg:
                try:
                    await status_msg.edit(f"❌ Auto-Create Failed: {e}")
                except Exception:
                    pass
        finally:
            if temp_client and temp_client.is_connected:
                await temp_client.stop()

        return [(sender, None)]

    async def process_user_caption(self, original_caption: str, user_id: int) -> Optional[str]:
        """Process caption with user preferences (returns None if Caption filter is OFF)"""
        if not self.is_filter_enabled(user_id, "caption"):
            return None

        custom_caption = self.user_caption_prefs.get(str(user_id), "") or self.db.get_user_data(user_id, "custom_caption", "")
        delete_words = set(self.db.get_user_data(user_id, "delete_words", []))
        replacements = self.db.get_user_data(user_id, "replacement_words", {})

        processed = original_caption or ""

        for word in delete_words:
            processed = processed.replace(word, "")

        for word, replacement in replacements.items():
            processed = processed.replace(word, replacement)

        if custom_caption:
            processed = f"{processed}\n\n{custom_caption}".strip()

        return processed if processed else None

    async def upload_with_pyrogram(self, file_path: str, user_id: int, target_chats: List[Tuple[int, Optional[int]]], caption: Optional[str], edit_msg=None):
        """Upload using Pyrogram with proper file type detection"""
        file_type = self.media_processor.get_file_type(file_path)
        thumb_path = self.get_thumbnail_path(user_id)
        target_chat_id, topic_id = target_chats[0]

        progress_args = ("╭──────────────╮\n│ **__Pyro Uploader__**\n├────────", edit_msg, time.time())

        try:
            if file_type == 'video':
                metadata = {}
                if 'video_metadata' in globals():
                    metadata = video_metadata(file_path)

                width = metadata.get('width', 0)
                height = metadata.get('height', 0)
                duration = metadata.get('duration', 0)

                if not thumb_path and 'screenshot' in globals():
                    try:
                        thumb_path = await screenshot(file_path, duration, user_id)
                    except Exception:
                        pass

                result = await app.send_video(
                    chat_id=target_chat_id,
                    video=file_path,
                    caption=caption,
                    height=height,
                    width=width,
                    duration=duration,
                    thumb=thumb_path,
                    reply_to_message_id=topic_id,
                    parse_mode=ParseMode.MARKDOWN,
                    progress=progress_bar,
                    progress_args=progress_args
                )

            elif file_type == 'photo':
                result = await app.send_photo(
                    chat_id=target_chat_id,
                    photo=file_path,
                    caption=caption,
                    reply_to_message_id=topic_id,
                    parse_mode=ParseMode.MARKDOWN,
                    progress=progress_bar,
                    progress_args=progress_args
                )

            elif file_type == 'audio':
                result = await app.send_audio(
                    chat_id=target_chat_id,
                    audio=file_path,
                    caption=caption,
                    reply_to_message_id=topic_id,
                    parse_mode=ParseMode.MARKDOWN,
                    progress=progress_bar,
                    progress_args=progress_args
                )

            else:
                result = await app.send_document(
                    chat_id=target_chat_id,
                    document=file_path,
                    caption=caption,
                    thumb=thumb_path,
                    reply_to_message_id=topic_id,
                    parse_mode=ParseMode.MARKDOWN,
                    progress=progress_bar,
                    progress_args=progress_args
                )

            await result.copy(LOG_GROUP)
            for tgt_id, tgt_topic in target_chats[1:]:
                try:
                    await result.copy(tgt_id, reply_to_message_id=tgt_topic)
                except Exception:
                    pass

            return result

        except Exception as e:
            await app.send_message(LOG_GROUP, f"**Pyrogram Upload Failed:** {str(e)}")
            raise
        finally:
            if edit_msg:
                try:
                    await edit_msg.delete()
                except Exception:
                    pass

    async def upload_with_telethon(self, file_path: str, user_id: int, target_chats: List[Tuple[int, Optional[int]]], caption: Optional[str], edit_msg=None):
        """Upload using Telethon (SpyLib) with enhanced features"""
        try:
            if edit_msg:
                await edit_msg.delete()

            progress_message = await gf.send_message(user_id, "**__SpyLib ⚡ Uploading...__**")
            html_caption = await self.caption_formatter.markdown_to_html(caption) if caption else ""
            target_chat_id, topic_id = target_chats[0]

            uploaded = await fast_upload(
                gf, file_path,
                reply=progress_message,
                name=None,
                progress_bar_function=lambda done, total: self.progress_manager.calculate_progress(done, total, user_id, "SpyLib"),
                user_id=user_id
            )

            await progress_message.delete()

            attributes = []
            file_type = self.media_processor.get_file_type(file_path)

            if file_type == 'video':
                if 'video_metadata' in globals():
                    metadata = video_metadata(file_path)
                    duration = metadata.get('duration', 0)
                    width = metadata.get('width', 0)
                    height = metadata.get('height', 0)
                    attributes = [DocumentAttributeVideo(
                        duration=duration, w=width, h=height, supports_streaming=True
                    )]

            thumb_path = self.get_thumbnail_path(user_id)

            sent_msg = await gf.send_file(
                target_chat_id,
                uploaded,
                caption=html_caption,
                attributes=attributes,
                reply_to=topic_id,
                parse_mode='html',
                thumb=thumb_path
            )

            await gf.send_file(
                LOG_GROUP,
                uploaded,
                caption=html_caption,
                attributes=attributes,
                parse_mode='html',
                thumb=thumb_path
            )

            for tgt_id, tgt_topic in target_chats[1:]:
                try:
                    await gf.send_file(
                        tgt_id, uploaded, caption=html_caption,
                        attributes=attributes, reply_to=tgt_topic,
                        parse_mode='html', thumb=thumb_path
                    )
                except Exception:
                    pass

            return sent_msg

        except Exception as e:
            await app.send_message(LOG_GROUP, f"**SpyLib Upload Failed:** {str(e)}")
            raise

    async def handle_large_file_upload(self, file_path: str, sender: int, edit_msg, caption: Optional[str], target_chats: List[Tuple[int, Optional[int]]]):
        """Handle files larger than 2GB using pro client"""
        if not self.pro_client:
            await edit_msg.edit('**❌ 4GB upload not available - Pro client not configured**')
            return

        await edit_msg.edit('**✅ 4GB upload starting...**')

        file_type = self.media_processor.get_file_type(file_path)
        thumb_path = self.get_thumbnail_path(sender)

        progress_args = ("╭──────────────╮\n│ **__4GB Uploader ⚡__**\n├────────", edit_msg, time.time())

        try:
            if file_type == 'video':
                metadata = {}
                if 'video_metadata' in globals():
                    metadata = video_metadata(file_path)

                result = await self.pro_client.send_video(
                    LOG_GROUP,
                    video=file_path,
                    caption=caption,
                    thumb=thumb_path,
                    height=metadata.get('height', 0),
                    width=metadata.get('width', 0),
                    duration=metadata.get('duration', 0),
                    progress=progress_bar,
                    progress_args=progress_args
                )
            else:
                result = await self.pro_client.send_document(
                    LOG_GROUP,
                    document=file_path,
                    caption=caption,
                    thumb=thumb_path,
                    progress=progress_bar,
                    progress_args=progress_args
                )

            free_check = 0
            if 'chk_user' in globals():
                free_check = await chk_user(sender, sender)

            for tgt_id, tgt_topic in target_chats:
                try:
                    if free_check == 1:
                        reply_markup = InlineKeyboardMarkup([[
                            InlineKeyboardButton("💎 Get Premium to Forward", url="https://t.me/kingofpatal")
                        ]])
                        await app.copy_message(tgt_id, LOG_GROUP, result.id, protect_content=True, reply_markup=reply_markup, reply_to_message_id=tgt_topic)
                    else:
                        await app.copy_message(tgt_id, LOG_GROUP, result.id, reply_to_message_id=tgt_topic)
                except Exception:
                    pass

        except Exception as e:
            print(f"Large file upload error: {e}")
            await app.send_message(LOG_GROUP, f"**4GB Upload Error:** {str(e)}")
        finally:
            await edit_msg.delete()

    async def handle_message_download(self, userbot, sender: int, edit_id: int, msg_link: str, offset: int, message):
        """Main message processing function with enhanced error handling"""
        edit_msg = None
        file_path = None

        try:
            msg_link = msg_link.split("?single")[0]
            protected_channels = self.db.get_protected_channels()

            chat_id, msg_id = await self._parse_message_link(msg_link, offset, protected_channels, sender, edit_id)
            if not chat_id:
                return

            msg = await userbot.get_messages(chat_id, msg_id)
            if not msg or msg.service or msg.empty:
                await app.delete_messages(sender, edit_id)
                return

            # Apply media/message filters before creating channels or downloading
            filter_key = self.get_filter_key_for_message(msg)
            if filter_key and not self.is_filter_enabled(sender, filter_key):
                await app.delete_messages(sender, edit_id)
                return

            source_title = getattr(msg.chat, "title", None) or getattr(msg.chat, "first_name", None) or "Channel"
            target_chats = await self.resolve_target_chats(sender, chat_id, source_title, userbot)
            target_chat_id, topic_id = target_chats[0]

            if await self._handle_special_messages(msg, target_chats, edit_id, sender):
                return

            if not msg.media:
                return

            filename, file_size, media_type = self.media_processor.get_media_info(msg)

            if await self._handle_direct_media(msg, target_chats, edit_id, media_type, sender):
                return

            edit_msg = await app.edit_message_text(sender, edit_id, "**📥 Downloading...**")

            progress_args = ("╭──────────────╮\n│ **__Downloading...__**\n├────────", edit_msg, time.time())
            file_path = await userbot.download_media(
                msg, file_name=filename, progress=progress_bar, progress_args=progress_args
            )

            caption = await self.process_user_caption(msg.caption.markdown if msg.caption else "", sender)
            file_path = await self.file_ops.process_filename(file_path, sender)

            if media_type == "photo":
                result = await app.send_photo(target_chat_id, file_path, caption=caption, reply_to_message_id=topic_id)
                await result.copy(LOG_GROUP)
                for tgt_id, tgt_topic in target_chats[1:]:
                    try:
                        await result.copy(tgt_id, reply_to_message_id=tgt_topic)
                    except Exception:
                        pass
                await edit_msg.delete()
                return

            upload_method = self.db.get_user_data(sender, "upload_method", "Pyrogram")

            if file_size > self.config.SIZE_LIMIT:
                free_check = 0
                if 'chk_user' in globals():
                    free_check = await chk_user(chat_id, sender)

                if free_check == 1 or not self.pro_client:
                    await edit_msg.delete()
                    await self.file_ops.split_large_file(
                        file_path, app, sender, target_chats, caption,
                        allow_caption=self.is_filter_enabled(sender, "caption")
                    )
                    return
                else:
                    await self.handle_large_file_upload(file_path, sender, edit_msg, caption, target_chats)
                    return

            if upload_method == "Telethon" and gf:
                await self.upload_with_telethon(file_path, sender, target_chats, caption, edit_msg)
            else:
                await self.upload_with_pyrogram(file_path, sender, target_chats, caption, edit_msg)

        except (ChannelBanned, ChannelInvalid, ChannelPrivate, ChatIdInvalid, ChatInvalid, PeerIdInvalid) as e:
            await app.edit_message_text(sender, edit_id, f"❌ Access denied or Peer Invalid.\nError details: `{e}`")
        except Exception as e:
            print(f"Error in message handling: {e}")
            await app.send_message(LOG_GROUP, f"**Error:** {str(e)}")
        finally:
            if file_path:
                await self.file_ops._cleanup_file(file_path)
            gc.collect()

    async def _parse_message_link(self, msg_link: str, offset: int, protected_channels: Set[int], sender: int, edit_id: int) -> Tuple[Optional[int], Optional[int]]:
        """Parse different types of message links"""
        if 't.me/c/' in msg_link or 't.me/b/' in msg_link:
            parts = msg_link.split("/")
            if 't.me/b/' in msg_link:
                chat_id = parts[-2]
                msg_id = int(parts[-1]) + offset
            else:
                chat_id = int('-100' + parts[parts.index('c') + 1])
                msg_id = int(parts[-1]) + offset

            if chat_id in protected_channels:
                await app.edit_message_text(sender, edit_id, "❌ This channel is protected by **Team SPY**.")
                return None, None

            return chat_id, msg_id

        elif '/s/' in msg_link:
            await app.edit_message_text(sender, edit_id, "📖 Story Link Detected...")
            if not gf:
                await app.edit_message_text(sender, edit_id, "❌ Login required to save stories...")
                return None, None

            parts = msg_link.split("/")
            chat = f"-100{parts[3]}" if parts[3].isdigit() else parts[3]
            msg_id = int(parts[-1])
            await self._download_user_stories(gf, chat, msg_id, sender, edit_id)
            return None, None

        else:
            await app.edit_message_text(sender, edit_id, "🔗 Public link detected...")
            chat = msg_link.split("t.me/")[1].split("/")[0]
            msg_id = int(msg_link.split("/")[-1]) + offset
            await self._copy_public_message(app, gf, sender, chat, msg_id, edit_id)
            return None, None

    async def _handle_special_messages(self, msg, target_chats: List[Tuple[int, Optional[int]]], edit_id: int, sender: int) -> bool:
        """Handle special message types that don't require downloading"""
        target_chat_id, topic_id = target_chats[0]
        result = None

        if msg.media == MessageMediaType.WEB_PAGE_PREVIEW:
            result = await app.send_message(target_chat_id, msg.text.markdown, reply_to_message_id=topic_id)
        elif msg.text:
            result = await app.send_message(target_chat_id, msg.text.markdown, reply_to_message_id=topic_id)

        if result:
            await result.copy(LOG_GROUP)
            for tgt_id, tgt_topic in target_chats[1:]:
                try:
                    await result.copy(tgt_id, reply_to_message_id=tgt_topic)
                except Exception:
                    pass
            await app.delete_messages(sender, edit_id)
            return True

        return False

    async def _handle_direct_media(self, msg, target_chats: List[Tuple[int, Optional[int]]], edit_id: int, media_type: str, sender: int) -> bool:
        """Handle media that can be sent directly without downloading"""
        result = None
        target_chat_id, topic_id = target_chats[0]

        try:
            if media_type == "sticker":
                result = await app.send_sticker(target_chat_id, msg.sticker.file_id, reply_to_message_id=topic_id)
            elif media_type == "voice":
                voice_caption = await self.process_user_caption(msg.caption.markdown if msg.caption else "", sender)
                result = await app.send_voice(target_chat_id, msg.voice.file_id, caption=voice_caption, reply_to_message_id=topic_id)
            elif media_type == "video_note":
                result = await app.send_video_note(target_chat_id, msg.video_note.file_id, reply_to_message_id=topic_id)

            if result:
                await result.copy(LOG_GROUP)
                for tgt_id, tgt_topic in target_chats[1:]:
                    try:
                        await result.copy(tgt_id, reply_to_message_id=tgt_topic)
                    except Exception:
                        pass
                try:
                    await app.delete_messages(sender, edit_id)
                except Exception:
                    pass
                return True

        except Exception as e:
            print(f"Direct media send failed: {e}")
            return False

        return False

    async def _download_user_stories(self, userbot, chat_id: str, msg_id: int, sender: int, edit_id: int):
        """Download and send user stories"""
        try:
            edit_msg = await app.edit_message_text(sender, edit_id, "📖 Downloading Story...")
            story = await userbot.get_stories(chat_id, msg_id)

            if not story or not story.media:
                await edit_msg.edit("❌ No story available or no media.")
                return

            file_path = await userbot.download_media(story)
            await edit_msg.edit("📤 Uploading Story...")

            if story.media == MessageMediaType.VIDEO:
                await app.send_video(sender, file_path)
            elif story.media == MessageMediaType.DOCUMENT:
                await app.send_document(sender, file_path)
            elif story.media == MessageMediaType.PHOTO:
                await app.send_photo(sender, file_path)

            if file_path and os.path.exists(file_path):
                os.remove(file_path)
            await edit_msg.edit("✅ Story processed successfully.")

        except RPCError as e:
            await app.edit_message_text(sender, edit_id, f"❌ Error: {e}")

    async def _copy_public_message(self, app_client, userbot, sender: int, chat_id: str, message_id: int, edit_id: int):
        """Handle copying from public channels/groups"""
        file_path = None

        try:
            msg = await app_client.get_messages(chat_id, message_id)
            custom_caption = self.user_caption_prefs.get(str(sender), "") or self.db.get_user_data(sender, "custom_caption", "")

            if msg and not msg.empty:
                filter_key = self.get_filter_key_for_message(msg)
                if filter_key and not self.is_filter_enabled(sender, filter_key):
                    await app.delete_messages(sender, edit_id)
                    return

                source_title = getattr(msg.chat, "title", None) or chat_id
                target_chats = await self.resolve_target_chats(sender, msg.chat.id if msg.chat else chat_id, source_title, userbot)
                target_chat_id, topic_id = target_chats[0]
                final_caption = await self._format_caption_with_custom(msg.caption or '', sender, custom_caption)

                if msg.media and not msg.document and not msg.video:
                    if msg.photo:
                        result = await app_client.send_photo(target_chat_id, msg.photo.file_id, caption=final_caption, reply_to_message_id=topic_id)
                    elif msg.sticker:
                        result = await app_client.send_sticker(target_chat_id, msg.sticker.file_id, reply_to_message_id=topic_id)
                    elif msg.voice:
                        result = await app_client.send_voice(target_chat_id, msg.voice.file_id, caption=final_caption, reply_to_message_id=topic_id)
                    elif msg.video_note:
                        result = await app_client.send_video_note(target_chat_id, msg.video_note.file_id, reply_to_message_id=topic_id)
                    elif msg.video:
                        result = await app_client.send_video(target_chat_id, msg.video.file_id, caption=final_caption, reply_to_message_id=topic_id)
                    elif msg.document:
                        result = await app_client.send_document(target_chat_id, msg.document.file_id, caption=final_caption, reply_to_message_id=topic_id)

                    if 'result' in locals():
                        await result.copy(LOG_GROUP)
                        for tgt_id, tgt_topic in target_chats[1:]:
                            try:
                                await result.copy(tgt_id, reply_to_message_id=tgt_topic)
                            except Exception:
                                pass
                        await app.delete_messages(sender, edit_id)
                        return

                elif msg.text:
                    result = await app_client.copy_message(target_chat_id, chat_id, message_id, reply_to_message_id=topic_id)
                    await result.copy(LOG_GROUP)
                    for tgt_id, tgt_topic in target_chats[1:]:
                        try:
                            await result.copy(tgt_id, reply_to_message_id=tgt_topic)
                        except Exception:
                            pass
                    await app.delete_messages(sender, edit_id)
                    return

            if userbot:
                edit_msg = await app.edit_message_text(sender, edit_id, "🔄 Trying alternative method...")
                try:
                    await userbot.join_chat(chat_id)
                except Exception:
                    pass

                chat_obj = await userbot.get_chat(f"@{chat_id}")
                real_chat_id = chat_obj.id
                source_title = getattr(chat_obj, "title", None) or chat_id

                msg = await userbot.get_messages(real_chat_id, message_id)

                if not msg or msg.service or msg.empty:
                    await edit_msg.edit("❌ Message not found or inaccessible")
                    return

                filter_key = self.get_filter_key_for_message(msg)
                if filter_key and not self.is_filter_enabled(sender, filter_key):
                    await edit_msg.delete()
                    return

                target_chats = await self.resolve_target_chats(sender, real_chat_id, source_title, userbot)
                target_chat_id, topic_id = target_chats[0]

                if msg.text:
                    result = await app_client.send_message(target_chat_id, msg.text.markdown, reply_to_message_id=topic_id)
                    for tgt_id, tgt_topic in target_chats[1:]:
                        try:
                            await result.copy(tgt_id, reply_to_message_id=tgt_topic)
                        except Exception:
                            pass
                    await edit_msg.delete()
                    return

                filename, file_size, media_type = self.media_processor.get_media_info(msg)

                if await self._handle_direct_media(msg, target_chats, edit_msg.id, media_type, sender):
                    return

                final_caption = await self._format_caption_with_custom(msg.caption.markdown if msg.caption else "", sender, custom_caption)

                progress_args = ("Downloading...", edit_msg, time.time())
                file_path = await userbot.download_media(msg, progress=progress_bar, progress_args=progress_args)
                file_path = await self.file_ops.process_filename(file_path, sender)

                if media_type == "photo":
                    result = await app_client.send_photo(target_chat_id, file_path, caption=final_caption, reply_to_message_id=topic_id)
                    for tgt_id, tgt_topic in target_chats[1:]:
                        try:
                            await result.copy(tgt_id, reply_to_message_id=tgt_topic)
                        except Exception:
                            pass
                    await edit_msg.delete()
                elif file_size > self.config.SIZE_LIMIT:
                    free_check = 0
                    if 'chk_user' in globals():
                        free_check = await chk_user(real_chat_id, sender)

                    if free_check == 1 or not self.pro_client:
                        await edit_msg.delete()
                        await self.file_ops.split_large_file(
                            file_path, app_client, sender, target_chats, final_caption,
                            allow_caption=self.is_filter_enabled(sender, "caption")
                        )
                        return
                    else:
                        await self.handle_large_file_upload(file_path, sender, edit_msg, final_caption, target_chats)
                        return
                else:
                    upload_method = self.db.get_user_data(sender, "upload_method", "Pyrogram")
                    if upload_method == "Telethon":
                        await self.upload_with_telethon(file_path, sender, target_chats, final_caption, edit_msg)
                    else:
                        await self.upload_with_pyrogram(file_path, sender, target_chats, final_caption, edit_msg)

        except Exception as e:
            print(f"Public message copy error: {e}")
        finally:
            if file_path:
                await self.file_ops._cleanup_file(file_path)

    async def _format_caption_with_custom(self, original_caption: str, sender: int, custom_caption: str) -> Optional[str]:
        """Format caption with user preferences (returns None if Caption filter is OFF)"""
        if not self.is_filter_enabled(sender, "caption"):
            return None

        delete_words = set(self.db.get_user_data(sender, "delete_words", []))
        replacements = self.db.get_user_data(sender, "replacement_words", {})

        processed = original_caption
        for word in delete_words:
            processed = processed.replace(word, '  ')

        for word, replace_word in replacements.items():
            processed = processed.replace(word, replace_word)

        if custom_caption:
            return f"{processed}\n\n__**{custom_caption}**__" if processed else f"__**{custom_caption}**__"
        return processed if processed else None

    @staticmethod
    def get_settings_panel_content() -> Tuple[str, list]:
        """Return settings panel caption and buttons"""
        buttons = [
            [Button.inline("Target Channel", b'targetchannel_menu'), Button.inline("Set Rename Tag", b'setrename')],
            [Button.inline("Caption", b'setcaption'), Button.inline("Replace Words", b'setreplacement')],
            [Button.inline("Remove Words", b'delete'), Button.inline("Reset All", b'reset')],
            [Button.inline("Session Login", b'addsession'), Button.inline("Logout", b'logout')],
            [Button.inline("Set Thumbnail", b'setthumb'), Button.inline("Remove Thumbnail", b'remthumb')],
            [Button.inline("PDF Watermark", b'pdfwt'), Button.inline("Video Watermark", b'watermark')],
            [Button.inline("Upload Method", b'uploadmethod'), Button.inline("Admins", b'admins_menu')],
            [Button.inline("Filter", b'filter_menu'), Button.inline("Clear Cache", b'clear_cache')],
            [Button.url("Report Issues", "https://t.me/team_spy_pro")]
        ]

        message = (
            "🛠 **Advanced Settings Panel**\n\n"
            "Customize your bot experience with these options:\n"
            "• Configure upload methods\n"
            "• Set custom captions and rename tags\n"
            "• Manage word filters and replacements\n"
            "• Filter media types & clear 30-day channel cache\n\n"
            "Select an option to get started!"
        )
        return message, buttons

    async def send_settings_panel(self, chat_id: int, user_id: int):
        """Send enhanced settings panel"""
        message, buttons = self.get_settings_panel_content()
        await gf.send_file(chat_id, file=self.config.SETTINGS_PIC, caption=message, buttons=buttons)


# Initialize the main bot instance
telegram_bot = SmartTelegramBot()

ADMIN_MENU_BUTTONS = [
    [Button.inline("Add Admins", b'add_admins'), Button.inline("Remove Admins", b'remove_admins')]
]


# Event Handlers
@gf.on(events.NewMessage(incoming=True, pattern='/settings'))
async def settings_command_handler(event):
    """Handle /settings command"""
    await telegram_bot.send_settings_panel(event.chat_id, event.sender_id)


@gf.on(events.CallbackQuery)
async def callback_query_handler(event):
    """Enhanced callback query handler with all features"""
    user_id = event.sender_id
    data = event.data

    if data == b'settings_back':
        message, buttons = telegram_bot.get_settings_panel_content()
        try:
            await event.edit(message, buttons=buttons)
        except Exception:
            pass
        await event.answer()

    elif data == b'filter_menu':
        text, buttons = telegram_bot.build_filter_panel(user_id)
        try:
            await event.edit(text, buttons=buttons)
        except Exception:
            pass
        await event.answer()

    elif data.startswith(b'toggle_filter_'):
        filter_key = data.decode('utf-8').replace('toggle_filter_', '', 1)
        if filter_key in DEFAULT_FILTERS:
            new_val, _ = telegram_bot.toggle_user_filter(user_id, filter_key)
            text, buttons = telegram_bot.build_filter_panel(user_id)
            try:
                await event.edit(text, buttons=buttons)
            except Exception:
                pass
            await event.answer(f"{FILTER_LABELS[filter_key]}: {'ON ✅' if new_val else 'OFF ❌'}")

    elif data == b'filter_all_on':
        telegram_bot.reset_user_filters(user_id)
        text, buttons = telegram_bot.build_filter_panel(user_id)
        try:
            await event.edit(text, buttons=buttons)
        except Exception:
            pass
        await event.answer("All filters turned ON ✅")

    elif data == b'clear_cache':
        removed = telegram_bot.clear_channel_cache(user_id)
        await event.answer("Cache cleared! ✅")
        await event.respond(
            f"✅ **Channel Cache Cleared!**\n\n"
            f"Removed `{removed}` saved 30-day source channel mapping(s).\n"
            f"Forwarding from any previous channel will now auto-create fresh channel(s)/group(s)."
        )

    elif data == b'targetchannel_menu':
        current_def = telegram_bot.default_copy_prefs.get(user_id) or telegram_bot.db.get_user_data(user_id, "default_copy_pref", "1C")
        manual_chat = telegram_bot.user_chat_ids.get(user_id) or telegram_bot.db.get_user_data(user_id, "manual_chat_id", None)
        status_txt = f"Manual Chat ID (`{manual_chat}`)" if manual_chat else f"Auto-Create (`{current_def}`)"

        buttons = [
            [Button.inline(f"Default settings ({current_def})", b'default_settings')],
            [Button.inline("Set chat id", b'setchat')],
            [Button.inline("⬅️ Back", b'settings_back')]
        ]
        await event.edit(f"🎯 **Target Channel Settings**\n\n**Current Mode:** {status_txt}\n\nChoose an option below:", buttons=buttons)

    elif data == b'default_settings':
        current_def = telegram_bot.default_copy_prefs.get(user_id) or telegram_bot.db.get_user_data(user_id, "default_copy_pref", "1C")
        telegram_bot.user_sessions[user_id] = 'default_settings'
        await event.respond(
            f"⚙️ **Default Settings (Current: `{current_def}`)**\n\n"
            "Send no of copies (e.g., `2G` for 2 groups, `2C` for 2 channels).\n"
            "*(Note: Channels/Groups will be auto-created with the source channel's name when you forward a link)*:"
        )

    elif data == b'setchat':
        telegram_bot.user_sessions[user_id] = 'setchat'
        await event.respond("💬 **Set Target Chat**\n\nSend the chat ID (or comma-separated IDs) where files should be sent:")

    elif data in (b'admins_menu', b'setadmins'):
        current_admins = telegram_bot.get_saved_admins(user_id)
        admins_str = ", ".join(f"`@{u}`" for u in current_admins) if current_admins else "None"
        buttons = ADMIN_MENU_BUTTONS + [[Button.inline("⬅️ Back", b'settings_back')]]
        await event.edit(
            f"👑 **Admins:** {admins_str}\n\nYou can add or remove admins from here.",
            buttons=buttons
        )

    elif data == b'add_admins':
        telegram_bot.user_sessions[user_id] = 'add_admins'
        await event.respond("Send **1** `@username` to add:")

    elif data == b'remove_admins':
        current_admins = telegram_bot.get_saved_admins(user_id)
        if not current_admins:
            await event.respond("❌ No admins added yet.", buttons=ADMIN_MENU_BUTTONS)
        else:
            admins_str = ", ".join(f"`@{u}`" for u in current_admins)
            telegram_bot.user_sessions[user_id] = 'remove_admins'
            await event.respond(f"👑 **Admins:** {admins_str}\n\nSend **1** `@username` to remove (or send `all`):")

    elif data == b'uploadmethod':
        current_method = telegram_bot.db.get_user_data(user_id, "upload_method", "Pyrogram")
        pyro_check = " ✅" if current_method == "Pyrogram" else ""
        tele_check = " ✅" if current_method == "Telethon" else ""

        buttons = [
            [Button.inline(f"Pyrogram v2{pyro_check}", b'pyrogram')],
            [Button.inline(f"SpyLib v1 ⚡{tele_check}", b'telethon')],
            [Button.inline("⬅️ Back", b'settings_back')]
        ]
        await event.edit(
            "📤 **Choose Upload Method:**\n\n"
            "**Pyrogram v2:** Standard, reliable uploads\n"
            "**SpyLib v1 ⚡:** Advanced features, beta version\n\n"
            "**Note:** SpyLib is built on Telethon and offers enhanced capabilities.",
            buttons=buttons
        )

    elif data == b'pyrogram':
        telegram_bot.db.save_user_data(user_id, "upload_method", "Pyrogram")
        await event.edit("✅ Upload method set to **Pyrogram v2**")

    elif data == b'telethon':
        telegram_bot.db.save_user_data(user_id, "upload_method", "Telethon")
        await event.edit("✅ Upload method set to **SpyLib v1 ⚡**\n\nThanks for helping us test this advanced library!")

    elif data == b'logout':
        await odb.remove_session(user_id)
        user_data = await odb.get_data(user_id)
        message = "✅ Logged out successfully!" if user_data and user_data.get("session") is None else "❌ You are not logged in."
        await event.respond(message)

    elif data == b'addsession':
        telegram_bot.user_sessions[user_id] = 'addsession'
        await event.respond("🔑 **Session Login**\n\nSend your Pyrogram V2 session string:")

    elif data == b'setrename':
        telegram_bot.user_sessions[user_id] = 'setrename'
        await event.respond("🏷 **Set Rename Tag**\n\nSend the tag to append to filenames:")

    elif data == b'setcaption':
        telegram_bot.user_sessions[user_id] = 'setcaption'
        await event.respond("📝 **Set Custom Caption**\n\nSend the caption to add to all files:")

    elif data == b'setreplacement':
        telegram_bot.user_sessions[user_id] = 'setreplacement'
        await event.respond(
            "🔄 **Word Replacement**\n\n"
            "Send replacement rules in format:\n"
            "`'OLD_WORD' 'NEW_WORD'`\n\n"
            "Example: `'sample' 'example'`"
        )

    elif data == b'delete':
        telegram_bot.user_sessions[user_id] = 'deleteword'
        await event.respond(
            "🗑 **Delete Words**\n\n"
            "Send words separated by spaces to remove them from captions/filenames:"
        )

    elif data == b'setthumb':
        telegram_bot.pending_photos.add(user_id)
        await event.respond("🖼 **Set Thumbnail**\n\nSend a photo to use as thumbnail for videos:")

    elif data == b'remthumb':
        thumb_path = f'{user_id}.jpg'
        if os.path.exists(thumb_path):
            os.remove(thumb_path)
            await event.respond('✅ Thumbnail removed successfully!')
        else:
            await event.respond("❌ No thumbnail found to remove.")

    elif data == b'pdfwt':
        await event.respond("🚧 **PDF Watermark**\n\nThis feature is under development...")

    elif data == b'watermark':
        await event.respond("🚧 **Video Watermark**\n\nThis feature is under development...")

    elif data == b'reset':
        try:
            success = telegram_bot.db.reset_user_data(user_id)
            telegram_bot.user_chat_ids.pop(user_id, None)
            telegram_bot.default_copy_prefs.pop(user_id, None)
            telegram_bot.user_rename_prefs.pop(str(user_id), None)
            telegram_bot.user_caption_prefs.pop(str(user_id), None)

            keys_to_del = [k for k in telegram_bot.auto_created_cache if k.startswith(f"{user_id}:")]
            for k in keys_to_del:
                del telegram_bot.auto_created_cache[k]

            thumb_path = f"{user_id}.jpg"
            if os.path.exists(thumb_path):
                os.remove(thumb_path)

            if success:
                await event.respond("✅ All settings reset successfully (Reverted to default `1C` mode)!\n\nUse /logout to remove session.")
            else:
                await event.respond("❌ Error occurred while resetting settings.")
        except Exception as e:
            await event.respond(f"❌ Reset failed: {e}")


@gf.on(events.NewMessage(func=lambda e: e.sender_id in telegram_bot.pending_photos))
async def thumbnail_handler(event):
    """Handle thumbnail upload"""
    user_id = event.sender_id
    if event.photo:
        temp_path = await event.download_media()
        thumb_path = f'{user_id}.jpg'

        if os.path.exists(thumb_path):
            os.remove(thumb_path)

        os.rename(temp_path, f'./{user_id}.jpg')
        await event.respond('✅ Thumbnail saved successfully!')
    else:
        await event.respond('❌ Please send a photo. Try again.')

    telegram_bot.pending_photos.discard(user_id)


@gf.on(events.NewMessage)
async def user_input_handler(event):
    """Handle user input based on current session state"""
    user_id = event.sender_id

    if user_id in telegram_bot.user_sessions:
        session_type = telegram_bot.user_sessions[user_id]
        raw_text = (event.text or "").strip()

        if session_type == 'default_settings':
            match = re.match(r"^(\d+)([GCgc])$", raw_text)
            if not match:
                await event.respond("❌ **Invalid format!**\n\nUse something like `2G` or `2C`.")
            else:
                count = int(match.group(1))
                type_char = match.group(2).upper()

                if count > 10 or count < 1:
                    await event.respond("❌ **Limit exceeded!** Choose between 1 and 10.")
                else:
                    pref_str = f"{count}{type_char}"
                    telegram_bot.default_copy_prefs[user_id] = pref_str
                    telegram_bot.db.save_user_data(user_id, "default_copy_pref", pref_str)

                    telegram_bot.user_chat_ids.pop(user_id, None)
                    telegram_bot.db.save_user_data(user_id, "manual_chat_id", None)

                    await event.respond(
                        f"✅ **Default setting saved as `{pref_str}`!**\n\n"
                        f"Now whenever you forward/send a link from any channel, the bot will automatically check if a channel was created in the last 30 days. If not, it will create **{count} {'Group(s)' if type_char == 'G' else 'Channel(s)'}** named `<Channel Name> Copy 1, 2...` and upload there!"
                    )

        elif session_type == 'setchat':
            chat_id = raw_text
            telegram_bot.user_chat_ids[user_id] = chat_id
            telegram_bot.db.save_user_data(user_id, "manual_chat_id", chat_id)
            await event.respond(f"✅ Target chat manually set to:\n`{chat_id}`\n\n*(Auto-create disabled. Use Reset All or Default settings to re-enable auto-create)*")

        elif session_type == 'add_admins':
            uname, err = telegram_bot.parse_single_username(raw_text)
            if err:
                await event.respond(err, buttons=ADMIN_MENU_BUTTONS)
            else:
                existing = telegram_bot.get_saved_admins(user_id)
                if uname in existing:
                    all_str = ", ".join(f"`@{u}`" for u in existing)
                    await event.respond(
                        f"ℹ️ `@{uname}` is already an admin.\n👑 **Admins:** {all_str}",
                        buttons=ADMIN_MENU_BUTTONS
                    )
                else:
                    updated = existing + [uname]
                    telegram_bot.save_admins(user_id, updated)
                    all_str = ", ".join(f"`@{u}`" for u in updated)
                    await event.respond(
                        f"✅ Added `@{uname}`\n👑 **Admins:** {all_str}",
                        buttons=ADMIN_MENU_BUTTONS
                    )

        elif session_type == 'remove_admins':
            if raw_text.lower() == 'all':
                telegram_bot.save_admins(user_id, [])
                await event.respond("✅ All admins removed.\n👑 **Admins:** None", buttons=ADMIN_MENU_BUTTONS)
            else:
                uname, err = telegram_bot.parse_single_username(raw_text)
                if err:
                    await event.respond(err, buttons=ADMIN_MENU_BUTTONS)
                else:
                    existing = telegram_bot.get_saved_admins(user_id)
                    if uname not in existing:
                        all_str = ", ".join(f"`@{u}`" for u in existing) if existing else "None"
                        await event.respond(
                            f"❌ `@{uname}` not found in admins list.\n👑 **Admins:** {all_str}",
                            buttons=ADMIN_MENU_BUTTONS
                        )
                    else:
                        remaining = [u for u in existing if u != uname]
                        telegram_bot.save_admins(user_id, remaining)
                        left_str = ", ".join(f"`@{u}`" for u in remaining) if remaining else "None"
                        await event.respond(
                            f"✅ Removed `@{uname}`\n👑 **Admins:** {left_str}",
                            buttons=ADMIN_MENU_BUTTONS
                        )

        elif session_type == 'setrename':
            rename_tag = raw_text
            telegram_bot.user_rename_prefs[str(user_id)] = rename_tag
            telegram_bot.db.save_user_data(user_id, "rename_tag", rename_tag)
            await event.respond(f"✅ Rename tag set to: **{rename_tag}**")

        elif session_type == 'setcaption':
            custom_caption = raw_text
            telegram_bot.user_caption_prefs[str(user_id)] = custom_caption
            telegram_bot.db.save_user_data(user_id, "custom_caption", custom_caption)
            await event.respond(f"✅ Custom caption set to:\n\n**{custom_caption}**")

        elif session_type == 'setreplacement':
            match = re.match(r"'(.+)' '(.+)'", raw_text)
            if not match:
                await event.respond("❌ **Invalid format!**\n\nUse: `'OLD_WORD' 'NEW_WORD'`")
            else:
                old_word, new_word = match.groups()
                delete_words = set(telegram_bot.db.get_user_data(user_id, "delete_words", []))

                if old_word in delete_words:
                    await event.respond(f"❌ '{old_word}' is in delete list and cannot be replaced.")
                else:
                    replacements = telegram_bot.db.get_user_data(user_id, "replacement_words", {})
                    replacements[old_word] = new_word
                    telegram_bot.db.save_user_data(user_id, "replacement_words", replacements)
                    await event.respond(f"✅ Replacement saved:\n**'{old_word}' → '{new_word}'**")

        elif session_type == 'addsession':
            session_string = raw_text
            await odb.set_session(user_id, session_string)
            await event.respond("✅ Session string added successfully!")

        elif session_type == 'deleteword':
            words_to_delete = raw_text.split()
            delete_words = set(telegram_bot.db.get_user_data(user_id, "delete_words", []))
            delete_words.update(words_to_delete)
            telegram_bot.db.save_user_data(user_id, "delete_words", list(delete_words))
            await event.respond(f"✅ Words added to delete list:\n**{', '.join(words_to_delete)}**")

        # Clear session after handling
        if user_id in telegram_bot.user_sessions:
            del telegram_bot.user_sessions[user_id]


@gf.on(events.NewMessage(incoming=True, pattern='/lock'))
async def lock_channel_handler(event):
    """Channel locking command for owner"""
    if event.sender_id not in OWNER_ID:
        await event.respond("❌ You are not authorized to use this command.")
        return

    try:
        channel_id = int(event.text.split(' ')[1])
        success = telegram_bot.db.lock_channel(channel_id)

        if success:
            await event.respond(f"✅ Channel ID `{channel_id}` locked successfully.")
        else:
            await event.respond(f"❌ Failed to lock channel ID `{channel_id}`.")
    except (ValueError, IndexError):
        await event.respond("❌ **Invalid command format.**\n\nUse: `/lock CHANNEL_ID`")
    except Exception as e:
        await event.respond(f"❌ Error: {str(e)}")


# Main message handler function
async def get_msg(userbot, sender, edit_id, msg_link, i, message):
    """Main integration function"""
    await telegram_bot.handle_message_download(userbot, sender, edit_id, msg_link, i, message)


print("✅ Smart Telegram Bot initialized successfully!")
print("📊 Features loaded:")
print(f"   • Database: {'✅' if telegram_bot.db else '❌'}")
print(f"   • Pro Client (4GB): {'✅' if telegram_bot.pro_client else '❌'}")
print(f"   • Userbot: {'✅' if gf else '❌'}")
print(f"   • App Client: {'✅' if app else '❌'}")
