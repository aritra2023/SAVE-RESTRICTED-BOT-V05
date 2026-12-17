# ---------------------------------------------------
# File Name: get_func.py
# Description: A Pyrogram bot for downloading files from Telegram channels or groups 
#              and uploading them back to Telegram.
# Author: Gagan
# GitHub: https://github.com/devgaganin/
# Telegram: https://t.me/team_spy_pro
# YouTube: https://youtube.com/@dev_gagan
# Created: 2025-01-11
# Last Modified: 2025-01-11
# Version: 2.0.5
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
from pyrogram import Client, raw
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton, Message, ChatPrivileges
from pyrogram.errors import ChannelBanned, ChannelInvalid, ChannelPrivate, ChatIdInvalid, ChatInvalid, RPCError, PeerIdInvalid, FloodWait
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
    
    def get_protected_channels(self) -> Set[int]:
        try:
            return {doc["channel_id"] for doc in self.collection.find({"channel_id": {"$exists": True}})}
        except:
            return set()
    
    def lock_channel(self, channel_id: int) -> bool:
        try:
            self.collection.insert_one({"channel_id": channel_id})
            return True
        except:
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
                    "auto_channels": ""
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
        
        # Calculate speed and ETA
        speed = max(0, done - user_data.previous_done)
        elapsed_time = max(0.1, time.time() - user_data.previous_time)
        speed_mbps = (speed * 8) / (1024**2 * elapsed_time) if elapsed_time > 0 else 0
        eta_seconds = ((total - done) / speed) if speed > 0 else 0
        eta_min = eta_seconds / 60
        
        # Update progress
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
        
        # Process filename
        for word in delete_words:
            name = name.replace(word, "")
        
        for word, replacement in replacements.items():
            name = name.replace(word, replacement)
        
        # Normalize extension for videos
        if extension.lower() in self.config.VIDEO_EXTS and extension.lower() not in ['mp4']:
            extension = 'mp4'
        
        new_name = f"{name.strip()} {rename_tag}.{extension}"
        new_path = path.parent / new_name
        
        await asyncio.to_thread(os.rename, file_path, new_path)
        return str(new_path)
    
    async def split_large_file(self, file_path: str, app_client, sender: int, target_chats: List[Tuple[int, Optional[int]]], caption: str):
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

                    part_caption = f"{caption}\n\n**Part: {part_number + 1}**" if caption else f"**Part: {part_number + 1}**"
                    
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
                            try: await result.copy(tgt_id, reply_to_message_id=tgt_topic)
                            except: pass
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
        self.promoted_admins_cache: Set[Tuple[int, int, str]] = set()
        
        # Pro userbot reference
        self.pro_client = pro
        print(f"Pro client available: {'Yes' if self.pro_client else 'No'}")
    
    def get_thumbnail_path(self, user_id: int) -> Optional[str]:
        """Get user's custom thumbnail path"""
        thumb_path = f'{user_id}.jpg'
        return thumb_path if os.path.exists(thumb_path) else None
    
    def parse_target_chats(self, target: str) -> List[Tuple[int, Optional[int]]]:
        """Parse chat IDs and topic IDs from target string (comma-separated)"""
        targets = []
        for t in str(target).split(','):
            t = t.strip()
            if not t: continue
            if '/' in t:
                parts = t.split('/')
                targets.append((int(parts[0]), int(parts[1])))
            else:
                targets.append((int(t), None))
        return targets if targets else [(int(target), None)]

    def parse_usernames(self, raw_text: str) -> List[str]:
        """Extract valid Telegram usernames (without @) from text"""
        tokens = [t.strip() for t in re.split(r'[,\s]+', raw_text or "") if t.strip()]
        usernames = []
        seen = set()
        for token in tokens:
            cleaned = re.sub(r'^(https?://)?(t\.me|telegram\.me)/', '', token, flags=re.IGNORECASE)
            cleaned = cleaned.lstrip('@').strip().lower()
            if re.match(r'^[a-z][a-z0-9_]{3,31}$', cleaned) and cleaned not in seen:
                seen.add(cleaned)
                usernames.append(cleaned)
        return usernames

    def get_saved_admins(self, user_id: int) -> List[str]:
        """Return saved admin usernames only (filters out legacy numeric IDs)"""
        raw_list = self.db.get_user_data(user_id, "admin_ids", []) or []
        admins = []
        seen = set()
        for item in raw_list:
            if isinstance(item, str):
                cleaned = item.lstrip('@').strip().lower()
                if re.match(r'^[a-z][a-z0-9_]{3,31}$', cleaned) and cleaned not in seen:
                    seen.add(cleaned)
                    admins.append(cleaned)
        return admins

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

    def _build_raw_admin_rights_tiers(self, is_channel: bool) -> List[Any]:
        """Build ordered raw ChatAdminRights tiers covering 100% of Telegram Layer permissions"""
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
        """Invite/add user to channel or supergroup with FloodWait retry"""
        for _ in range(3):
            try:
                if input_channel and input_user:
                    await client.invoke(
                        raw.functions.channels.InviteToChannel(
                            channel=input_channel,
                            users=[input_user]
                        )
                    )
                else:
                    await client.add_chat_members(chat_id, target)
                await asyncio.sleep(1.5)
                return True, None
            except FloodWait as fw:
                await asyncio.sleep(fw.value + 1)
            except Exception as e:
                err_str = str(e)
                err_up = err_str.upper()
                if "ALREADY" in err_up:
                    return True, None
                print(f"Invite note ({target} -> {chat_id}): {err_str}")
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

        # Always invite regular users to BOTH channels & groups before promoting
        # (For bots in broadcast channels, Telegram requires direct EditAdmin)
        invite_err = None
        if not (is_bot and is_channel):
            _, invite_err = await self._safe_invite_user(client, input_channel, input_user, chat_id, target)

        if input_channel is None:
            # Basic group fallback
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
                    await asyncio.sleep(fw.value + 1)
                except Exception as e:
                    last_err = str(e)
                    err_up = last_err.upper()
                    if any(k in err_up for k in ("USER_NOT_PARTICIPANT", "CHAT_ADMIN_INVITE_REQUIRED")) and not retried_invite:
                        retried_invite = True
                        await self._safe_invite_user(client, input_channel, input_user, chat_id, target)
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
                    # Unsupported right flag in this tier -> try next tier
                    print(f"Tier rejected for {target} in {chat_id}: {last_err}")
                    break

        return False, (last_err or invite_err or "Promotion failed")

    async def _promote_custom_admins(self, sender: int, chat_ids: List[int], client_to_use: Any = None, force_type: Optional[str] = None, notify_errors: bool = True) -> List[str]:
        """Add and promote all saved custom admin usernames with full permissions across target chats"""
        admin_usernames = self.get_saved_admins(sender)
        if not admin_usernames or not chat_ids:
            return []

        pending_pairs = [
            (cid, uname)
            for cid in chat_ids
            for uname in admin_usernames
            if (sender, cid, uname) not in self.promoted_admins_cache
        ]
        if not pending_pairs:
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
                    print(f"Temp client start error for admin promotion: {e}")

        if not active_client:
            return []

        errors: List[str] = []
        me_username = ""
        resolved_peers: Dict[str, Any] = {}
        resolve_errors: Dict[str, str] = {}
        dialogs_loaded = False

        try:
            try:
                me = await active_client.get_me()
                me_username = (me.username or "").lower()
            except Exception:
                pass

            # Resolve each username ONCE before looping over channels
            unique_needed = list({uname for _, uname in pending_pairs if uname != me_username})
            for uname in unique_needed:
                for _ in range(3):
                    try:
                        u_peer = await active_client.resolve_peer(uname)
                        resolved_peers[uname] = u_peer
                        await asyncio.sleep(0.6)
                        break
                    except FloodWait as fw:
                        await asyncio.sleep(fw.value + 1)
                    except Exception as e:
                        resolve_errors[uname] = str(e)
                        break

            for cid in chat_ids:
                chat_admins_needed = [
                    uname for uname in admin_usernames
                    if (sender, cid, uname) not in self.promoted_admins_cache
                ]
                if not chat_admins_needed:
                    continue

                # Ensure active_client knows chat_id peer (important for in_memory temp_client on existing chats)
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
                    except Exception:
                        chat_peer = None

                if force_type in ('C', 'G'):
                    is_channel = (force_type == 'C')
                else:
                    is_channel = True
                    try:
                        chat_obj = await active_client.get_chat(cid)
                        chat_type_str = str(getattr(chat_obj, "type", "")).upper()
                        is_channel = ("CHANNEL" in chat_type_str) and ("GROUP" not in chat_type_str)
                    except Exception:
                        pass

                for uname in chat_admins_needed:
                    if uname == me_username:
                        self.promoted_admins_cache.add((sender, cid, uname))
                        continue

                    if uname not in resolved_peers:
                        err = resolve_errors.get(uname, "Username not found")
                        errors.append(f"`@{uname}` in `{cid}`: {err}")
                        self.promoted_admins_cache.add((sender, cid, uname))
                        continue

                    promoted, last_err = await self._promote_with_all_rights(
                        active_client,
                        cid,
                        uname,
                        is_channel,
                        is_bot=False,
                        user_peer=resolved_peers[uname],
                        chat_peer=chat_peer,
                    )

                    # Fallback via main bot (app) if userbot couldn't access an existing chat
                    if not promoted and chat_peer is None:
                        promoted, bot_err = await self._promote_with_all_rights(
                            app, cid, uname, is_channel, is_bot=False
                        )
                        if not promoted and bot_err:
                            last_err = bot_err

                    if promoted:
                        self.promoted_admins_cache.add((sender, cid, uname))
                        await asyncio.sleep(1.5)
                    else:
                        err_up = (last_err or "").upper()
                        if any(code in err_up for code in (
                            "USER_PRIVACY_RESTRICTED",
                            "USER_NOT_MUTUAL_CONTACT",
                            "USERNAME_NOT_OCCUPIED",
                            "USERNAME_INVALID",
                            "CHAT_ADMIN_REQUIRED",
                            "USER_CHANNELS_TOO_MUCH",
                            "USER_BANNED_IN_CHANNEL",
                        )):
                            self.promoted_admins_cache.add((sender, cid, uname))
                        errors.append(f"`@{uname}` in `{cid}`: {last_err}")
                        print(f"Failed to promote @{uname} in {cid}: {last_err}")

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
                        # THE MASTER TRICK: Tag the bot to force Telegram to send a push update
                        temp_msg = await user_client.send_message(cid, f"@{bot_username}")
                        # Sleep heavily to allow Telegram to process the mention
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
        auto_channels_db = self.db.get_user_data(sender, "auto_channels", {})
        source_key = str(source_chat_id)
        
        now = datetime.utcnow()
        if source_key in auto_channels_db:
            record = auto_channels_db[source_key]
            created_at = datetime.fromisoformat(record["created_at"])
            # If within 30 days and count matches
            if (now - created_at) < timedelta(days=30) and record.get("pref") == f"{count}{type_char}":
                existing_ids = [int(cid) for cid in record["chat_ids"]]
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
            
            # Resolve bot peer in userbot first so adding/promoting never fails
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
                
                # Add bot and promote with ALL permissions
                ok_bot, bot_err = await self._promote_with_all_rights(
                    client_to_use,
                    new_chat_id,
                    bot_username,
                    type_char == 'C',
                    is_bot=True,
                    user_peer=bot_peer,
                )
                if not ok_bot:
                    print(f"Bot promote failed in {new_chat_id}: {bot_err}")
                
                # Sync Peer ID with Main Bot (app) & Telethon (gf) using the PING trick
                try:
                    init_msg = await client_to_use.send_message(new_chat_id, f"@{bot_username}")
                    await asyncio.sleep(3)  # VERY IMPORTANT: Wait for Pyrogram to catch the update
                    
                    try: 
                        await app.get_chat(new_chat_id)  # Force Pyrogram to cache the peer
                    except Exception as catch_e:
                        print(f"Could not force cache immediately: {catch_e}")
                        
                    if gf:
                        try: await gf.get_entity(new_chat_id)
                        except: pass
                        
                    try:
                        await app.delete_messages(new_chat_id, init_msg.id)
                    except Exception:
                        await client_to_use.delete_messages(new_chat_id, init_msg.id)
                except Exception as e:
                    print(f"Peer cache handshake error for {new_chat_id}: {e}")

            if created_targets:
                # Promote all saved custom admins across all newly created channels/groups
                await self._promote_custom_admins(
                    sender,
                    [x[0] for x in created_targets],
                    client_to_use,
                    force_type=type_char
                )

                # Save to database with current timestamp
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
                try: await status_msg.edit(f"❌ Auto-Create Failed: {e}")
                except: pass
        finally:
            if temp_client and temp_client.is_connected:
                await temp_client.stop()
                
        return [(sender, None)]
    
    async def process_user_caption(self, original_caption: str, user_id: int) -> str:
        """Process caption with user preferences"""
        custom_caption = self.user_caption_prefs.get(str(user_id), "") or self.db.get_user_data(user_id, "custom_caption", "")
        delete_words = set(self.db.get_user_data(user_id, "delete_words", []))
        replacements = self.db.get_user_data(user_id, "replacement_words", {})
        
        # Process original caption
        processed = original_caption or ""
        
        # Remove delete words
        for word in delete_words:
            processed = processed.replace(word, "")
        
        # Apply replacements
        for word, replacement in replacements.items():
            processed = processed.replace(word, replacement)
        
        # Add custom caption
        if custom_caption:
            processed = f"{processed}\n\n{custom_caption}".strip()
        
        return processed if processed else None

    async def upload_with_pyrogram(self, file_path: str, user_id: int, target_chats: List[Tuple[int, Optional[int]]], caption: str, edit_msg=None):
        """Upload using Pyrogram with proper file type detection"""
        file_type = self.media_processor.get_file_type(file_path)
        thumb_path = self.get_thumbnail_path(user_id)
        target_chat_id, topic_id = target_chats[0]
        
        progress_args = ("╭──────────────╮\n│ **__Pyro Uploader__**\n├────────", edit_msg, time.time())
        
        try:
            if file_type == 'video':
                # Get video metadata
                metadata = {}
                if 'video_metadata' in globals():
                    metadata = video_metadata(file_path)
                
                width = metadata.get('width', 0)
                height = metadata.get('height', 0)
                duration = metadata.get('duration', 0)
                
                # Generate thumbnail if not exists
                if not thumb_path and 'screenshot' in globals():
                    try:
                        thumb_path = await screenshot(file_path, duration, user_id)
                    except:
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
                
            else:  # document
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
            
            # Copy to log group
            await result.copy(LOG_GROUP)
            # Copy to other targets
            for tgt_id, tgt_topic in target_chats[1:]:
                try: await result.copy(tgt_id, reply_to_message_id=tgt_topic)
                except: pass
            
            return result
            
        except Exception as e:
            await app.send_message(LOG_GROUP, f"**Pyrogram Upload Failed:** {str(e)}")
            raise
        finally:
            if edit_msg:
                try:
                    await edit_msg.delete()
                except:
                    pass

    async def upload_with_telethon(self, file_path: str, user_id: int, target_chats: List[Tuple[int, Optional[int]]], caption: str, edit_msg=None):
        """Upload using Telethon (SpyLib) with enhanced features"""
        try:
            if edit_msg:
                await edit_msg.delete()
            
            progress_message = await gf.send_message(user_id, "**__SpyLib ⚡ Uploading...__**")
            html_caption = await self.caption_formatter.markdown_to_html(caption)
            target_chat_id, topic_id = target_chats[0]
            
            # Upload file using fast_upload
            uploaded = await fast_upload(
                gf, file_path,
                reply=progress_message,
                name=None,
                progress_bar_function=lambda done, total: self.progress_manager.calculate_progress(done, total, user_id, "SpyLib"),
                user_id=user_id
            )
            
            await progress_message.delete()
            
            # Prepare attributes based on file type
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
            
            # Send to target chat
            sent_msg = await gf.send_file(
                target_chat_id,
                uploaded,
                caption=html_caption,
                attributes=attributes,
                reply_to=topic_id,
                parse_mode='html',
                thumb=thumb_path
            )
            
            # Send to log group
            await gf.send_file(
                LOG_GROUP,
                uploaded,
                caption=html_caption,
                attributes=attributes,
                parse_mode='html',
                thumb=thumb_path
            )
            
            # Send to remaining targets
            for tgt_id, tgt_topic in target_chats[1:]:
                try: 
                    await gf.send_file(
                        tgt_id, uploaded, caption=html_caption, 
                        attributes=attributes, reply_to=tgt_topic, 
                        parse_mode='html', thumb=thumb_path
                    )
                except: 
                    pass
            
            return sent_msg
            
        except Exception as e:
            await app.send_message(LOG_GROUP, f"**SpyLib Upload Failed:** {str(e)}")
            raise

    async def handle_large_file_upload(self, file_path: str, sender: int, edit_msg, caption: str, target_chats: List[Tuple[int, Optional[int]]]):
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

            # Check if user is premium or free
            free_check = 0
            if 'chk_user' in globals():
                free_check = await chk_user(sender, sender)

            # Copy to all targets
            for tgt_id, tgt_topic in target_chats:
                try:
                    if free_check == 1:
                        reply_markup = InlineKeyboardMarkup([[
                            InlineKeyboardButton("💎 Get Premium to Forward", url="https://t.me/kingofpatal")
                        ]])
                        await app.copy_message(tgt_id, LOG_GROUP, result.id, protect_content=True, reply_markup=reply_markup, reply_to_message_id=tgt_topic)
                    else:
                        await app.copy_message(tgt_id, LOG_GROUP, result.id, reply_to_message_id=tgt_topic)
                except:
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
            # Parse and validate message link
            msg_link = msg_link.split("?single")[0]
            protected_channels = self.db.get_protected_channels()
            
            # Extract chat and message info
            chat_id, msg_id = await self._parse_message_link(msg_link, offset, protected_channels, sender, edit_id)
            if not chat_id:
                return
            
            # Fetch message
            msg = await userbot.get_messages(chat_id, msg_id)
            if not msg or msg.service or msg.empty:
                await app.delete_messages(sender, edit_id)
                return
            
            # Resolve Target Chats (Checks last 30 days history, else auto-creates)
            source_title = getattr(msg.chat, "title", None) or getattr(msg.chat, "first_name", None) or "Channel"
            target_chats = await self.resolve_target_chats(sender, chat_id, source_title, userbot)
            target_chat_id, topic_id = target_chats[0]
            
            # Handle special message types
            if await self._handle_special_messages(msg, target_chats, edit_id, sender):
                return
                
            # Process media files
            if not msg.media:
                return
            
            filename, file_size, media_type = self.media_processor.get_media_info(msg)
            
            # Handle direct media types (voice, video_note, sticker)
            if await self._handle_direct_media(msg, target_chats, edit_id, media_type):
                return
            
            # Download file
            edit_msg = await app.edit_message_text(sender, edit_id, "**📥 Downloading...**")
            
            progress_args = ("╭──────────────╮\n│ **__Downloading...__**\n├────────", edit_msg, time.time())
            file_path = await userbot.download_media(
                msg, file_name=filename, progress=progress_bar, progress_args=progress_args
            )
            
            # Process caption and filename
            caption = await self.process_user_caption(msg.caption.markdown if msg.caption else "", sender)
            file_path = await self.file_ops.process_filename(file_path, sender)
            
            # Handle photos separately
            if media_type == "photo":
                result = await app.send_photo(target_chat_id, file_path, caption=caption, reply_to_message_id=topic_id)
                await result.copy(LOG_GROUP)
                for tgt_id, tgt_topic in target_chats[1:]:
                    try: await result.copy(tgt_id, reply_to_message_id=tgt_topic)
                    except: pass
                await edit_msg.delete()
                return
            
            # Check file size and handle accordingly
            upload_method = self.db.get_user_data(sender, "upload_method", "Pyrogram")
            
            if file_size > self.config.SIZE_LIMIT:
                free_check = 0
                if 'chk_user' in globals():
                    free_check = await chk_user(chat_id, sender)
                
                if free_check == 1 or not self.pro_client:
                    # Split file for free users or when pro client unavailable
                    await edit_msg.delete()
                    await self.file_ops.split_large_file(file_path, app, sender, target_chats, caption)
                    return
                else:
                    # Use 4GB uploader
                    await self.handle_large_file_upload(file_path, sender, edit_msg, caption, target_chats)
                    return
            
            # Regular upload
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
            # Cleanup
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
            # Handle story links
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
            # Handle public links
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
                try: await result.copy(tgt_id, reply_to_message_id=tgt_topic)
                except: pass
            await app.delete_messages(sender, edit_id)
            return True
            
        return False

    async def _handle_direct_media(self, msg, target_chats: List[Tuple[int, Optional[int]]], edit_id: int, media_type: str) -> bool:
        """Handle media that can be sent directly without downloading"""
        result = None
        target_chat_id, topic_id = target_chats[0]
        
        try:
            if media_type == "sticker":
                result = await app.send_sticker(target_chat_id, msg.sticker.file_id, reply_to_message_id=topic_id)
            elif media_type == "voice":
                result = await app.send_voice(target_chat_id, msg.voice.file_id, reply_to_message_id=topic_id)
            elif media_type == "video_note":
                result = await app.send_video_note(target_chat_id, msg.video_note.file_id, reply_to_message_id=topic_id)
            
            if result:
                await result.copy(LOG_GROUP)
                for tgt_id, tgt_topic in target_chats[1:]:
                    try: await result.copy(tgt_id, reply_to_message_id=tgt_topic)
                    except: pass
                await app.delete_messages(msg.chat.id, edit_id)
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
            # Try direct copy first
            msg = await app_client.get_messages(chat_id, message_id)
            custom_caption = self.user_caption_prefs.get(str(sender), "")
            
            if msg and not msg.empty:
                source_title = getattr(msg.chat, "title", None) or chat_id
                target_chats = await self.resolve_target_chats(sender, msg.chat.id if msg.chat else chat_id, source_title, userbot)
                target_chat_id, topic_id = target_chats[0]
                final_caption = await self._format_caption_with_custom(msg.caption or '', sender, custom_caption)

                if msg.media and not msg.document and not msg.video:
                    # For photos and other simple media
                    if msg.photo:
                        result = await app_client.send_photo(target_chat_id, msg.photo.file_id, caption=final_caption, reply_to_message_id=topic_id)
                    elif msg.video:
                        result = await app_client.send_video(target_chat_id, msg.video.file_id, caption=final_caption, reply_to_message_id=topic_id)
                    elif msg.document:
                        result = await app_client.send_document(target_chat_id, msg.document.file_id, caption=final_caption, reply_to_message_id=topic_id)
                    
                    if 'result' in locals():
                        await result.copy(LOG_GROUP)
                        for tgt_id, tgt_topic in target_chats[1:]:
                            try: await result.copy(tgt_id, reply_to_message_id=tgt_topic)
                            except: pass
                        await app.delete_messages(sender, edit_id)
                        return

                elif msg.text:
                    result = await app_client.copy_message(target_chat_id, chat_id, message_id, reply_to_message_id=topic_id)
                    await result.copy(LOG_GROUP)
                    for tgt_id, tgt_topic in target_chats[1:]:
                        try: await result.copy(tgt_id, reply_to_message_id=tgt_topic)
                        except: pass
                    await app.delete_messages(sender, edit_id)
                    return

            # If direct copy failed or restricted, try with userbot
            if userbot:
                edit_msg = await app.edit_message_text(sender, edit_id, "🔄 Trying alternative method...")
                try:
                    await userbot.join_chat(chat_id)
                except:
                    pass
                
                chat_obj = await userbot.get_chat(f"@{chat_id}")
                real_chat_id = chat_obj.id
                source_title = getattr(chat_obj, "title", None) or chat_id
                
                target_chats = await self.resolve_target_chats(sender, real_chat_id, source_title, userbot)
                target_chat_id, topic_id = target_chats[0]
                
                msg = await userbot.get_messages(real_chat_id, message_id)

                if not msg or msg.service or msg.empty:
                    await edit_msg.edit("❌ Message not found or inaccessible")
                    return

                if msg.text:
                    result = await app_client.send_message(target_chat_id, msg.text.markdown, reply_to_message_id=topic_id)
                    for tgt_id, tgt_topic in target_chats[1:]:
                        try: await result.copy(tgt_id, reply_to_message_id=tgt_topic)
                        except: pass
                    await edit_msg.delete()
                    return

                # Download and upload media
                final_caption = await self._format_caption_with_custom(msg.caption.markdown if msg.caption else "", sender, custom_caption)
                
                progress_args = ("Downloading...", edit_msg, time.time())
                file_path = await userbot.download_media(msg, progress=progress_bar, progress_args=progress_args)
                file_path = await self.file_ops.process_filename(file_path, sender)

                filename, file_size, media_type = self.media_processor.get_media_info(msg)

                if media_type == "photo":
                    result = await app_client.send_photo(target_chat_id, file_path, caption=final_caption, reply_to_message_id=topic_id)
                    for tgt_id, tgt_topic in target_chats[1:]:
                        try: await result.copy(tgt_id, reply_to_message_id=tgt_topic)
                        except: pass
                    await edit_msg.delete()
                elif file_size > self.config.SIZE_LIMIT:
                    free_check = 0
                    if 'chk_user' in globals():
                        free_check = await chk_user(real_chat_id, sender)
                    
                    if free_check == 1 or not self.pro_client:
                        await edit_msg.delete()
                        await self.file_ops.split_large_file(file_path, app_client, sender, target_chats, final_caption)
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

    async def _format_caption_with_custom(self, original_caption: str, sender: int, custom_caption: str) -> str:
        """Format caption with user preferences"""
        delete_words = set(self.db.get_user_data(sender, "delete_words", []))
        replacements = self.db.get_user_data(sender, "replacement_words", {})
        
        processed = original_caption
        for word in delete_words:
            processed = processed.replace(word, '  ')
        
        for word, replace_word in replacements.items():
            processed = processed.replace(word, replace_word)
        
        if custom_caption:
            return f"{processed}\n\n__**{custom_caption}**__" if processed else f"__**{custom_caption}**__"
        return processed

    async def send_settings_panel(self, chat_id: int, user_id: int):
        """Send enhanced settings panel"""
        buttons = [
            [Button.inline("Target Channel", b'targetchannel_menu'), Button.inline("Set Rename Tag", b'setrename')],
            [Button.inline("Caption", b'setcaption'), Button.inline("Replace Words", b'setreplacement')],
            [Button.inline("Remove Words", b'delete'), Button.inline("Reset All", b'reset')],
            [Button.inline("Session Login", b'addsession'), Button.inline("Logout", b'logout')],
            [Button.inline("Set Thumbnail", b'setthumb'), Button.inline("Remove Thumbnail", b'remthumb')],
            [Button.inline("PDF Watermark", b'pdfwt'), Button.inline("Video Watermark", b'watermark')],
            [Button.inline("Upload Method", b'uploadmethod'), Button.inline("Admins", b'admins_menu')],
            [Button.url("Report Issues", "https://t.me/team_spy_pro")]
        ]
        
        message = (
            "🛠 **Advanced Settings Panel**\n\n"
            "Customize your bot experience with these options:\n"
            "• Configure upload methods\n"
            "• Set custom captions and rename tags\n"
            "• Manage word filters and replacements\n"
            "• Handle thumbnails and watermarks\n\n"
            "Select an option to get started!"
        )
        
        await gf.send_file(chat_id, file=self.config.SETTINGS_PIC, caption=message, buttons=buttons)

# Initialize the main bot instance
telegram_bot = SmartTelegramBot()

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
    
    # Target channel menu logic
    if data == b'targetchannel_menu':
        current_def = telegram_bot.default_copy_prefs.get(user_id) or telegram_bot.db.get_user_data(user_id, "default_copy_pref", "1C")
        manual_chat = telegram_bot.user_chat_ids.get(user_id) or telegram_bot.db.get_user_data(user_id, "manual_chat_id", None)
        status_txt = f"Manual Chat ID (`{manual_chat}`)" if manual_chat else f"Auto-Create (`{current_def}`)"
        
        buttons = [
            [Button.inline(f"Default settings ({current_def})", b'default_settings')],
            [Button.inline("Set chat id", b'setchat')]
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
        buttons = [
            [Button.inline("Add Admins", b'add_admins'), Button.inline("Remove Admins", b'remove_admins')]
        ]
        await event.edit(
            f"👑 **Admins:** {admins_str}\n\nYou can add or remove admins from here.",
            buttons=buttons
        )

    elif data == b'add_admins':
        telegram_bot.user_sessions[user_id] = 'add_admins'
        await event.respond("Send `@username`(s) separated by space or comma to add:")

    elif data == b'remove_admins':
        current_admins = telegram_bot.get_saved_admins(user_id)
        if not current_admins:
            await event.respond("❌ No admins added yet.")
        else:
            admins_str = ", ".join(f"`@{u}`" for u in current_admins)
            telegram_bot.user_sessions[user_id] = 'remove_admins'
            await event.respond(f"👑 **Admins:** {admins_str}\n\nSend `@username`(s) to remove (or send `all`):")

    # Upload method selection
    elif data == b'uploadmethod':
        current_method = telegram_bot.db.get_user_data(user_id, "upload_method", "Pyrogram")
        pyro_check = " ✅" if current_method == "Pyrogram" else ""
        tele_check = " ✅" if current_method == "Telethon" else ""
        
        buttons = [
            [Button.inline(f"Pyrogram v2{pyro_check}", b'pyrogram')],
            [Button.inline(f"SpyLib v1 ⚡{tele_check}", b'telethon')]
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

    # Session management
    elif data == b'logout':
        await odb.remove_session(user_id)
        user_data = await odb.get_data(user_id)
        message = "✅ Logged out successfully!" if user_data and user_data.get("session") is None else "❌ You are not logged in."
        await event.respond(message)

    elif data == b'addsession':
        telegram_bot.user_sessions[user_id] = 'addsession'
        await event.respond("🔑 **Session Login**\n\nSend your Pyrogram V2 session string:")

    # Settings configuration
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

    # Thumbnail management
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

    # Watermark features (placeholder)
    elif data == b'pdfwt':
        await event.respond("🚧 **PDF Watermark**\n\nThis feature is under development...")

    elif data == b'watermark':
        await event.respond("🚧 **Video Watermark**\n\nThis feature is under development...")

    # Reset all settings
    elif data == b'reset':
        try:
            success = telegram_bot.db.reset_user_data(user_id)
            telegram_bot.user_chat_ids.pop(user_id, None)
            telegram_bot.default_copy_prefs.pop(user_id, None)
            telegram_bot.user_rename_prefs.pop(str(user_id), None)
            telegram_bot.user_caption_prefs.pop(str(user_id), None)
            
            # Clear auto-created cache for this user
            keys_to_del = [k for k in telegram_bot.auto_created_cache if k.startswith(f"{user_id}:")]
            for k in keys_to_del:
                del telegram_bot.auto_created_cache[k]
            
            # Remove thumbnail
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
                    
                    # Clear manual chat ID so auto-create mode activates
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
            new_admins = telegram_bot.parse_usernames(raw_text)
            if not new_admins:
                await event.respond("❌ Send valid `@username`(s) only.")
            else:
                existing = telegram_bot.get_saved_admins(user_id)
                added = [u for u in new_admins if u not in existing]
                updated = existing + added
                telegram_bot.db.save_user_data(user_id, "admin_ids", updated)
                telegram_bot.promoted_admins_cache = {
                    item for item in telegram_bot.promoted_admins_cache if item[0] != user_id
                }
                all_str = ", ".join(f"`@{u}`" for u in updated)
                if added:
                    added_str = ", ".join(f"`@{u}`" for u in added)
                    await event.respond(f"✅ Added: {added_str}\n👑 **Admins:** {all_str}")
                else:
                    await event.respond(f"ℹ️ Already in admins list.\n👑 **Admins:** {all_str}")

        elif session_type == 'remove_admins':
            telegram_bot.promoted_admins_cache = {
                item for item in telegram_bot.promoted_admins_cache if item[0] != user_id
            }
            if raw_text.lower() == 'all':
                telegram_bot.db.save_user_data(user_id, "admin_ids", [])
                await event.respond("✅ All admins removed.")
            else:
                to_remove = set(telegram_bot.parse_usernames(raw_text))
                existing = telegram_bot.get_saved_admins(user_id)
                removed = [u for u in existing if u in to_remove]
                remaining = [u for u in existing if u not in to_remove]
                if not removed:
                    await event.respond("❌ Username not found in admins list.")
                else:
                    telegram_bot.db.save_user_data(user_id, "admin_ids", remaining)
                    rem_str = ", ".join(f"`@{u}`" for u in removed)
                    left_str = ", ".join(f"`@{u}`" for u in remaining) if remaining else "None"
                    await event.respond(f"✅ Removed: {rem_str}\n👑 **Admins:** {left_str}")
                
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
print(f"📊 Features loaded:")
print(f"   • Database: {'✅' if telegram_bot.db else '❌'}")
print(f"   • Pro Client (4GB): {'✅' if telegram_bot.pro_client else '❌'}")
print(f"   • Userbot: {'✅' if gf else '❌'}")
print(f"   • App Client: {'✅' if app else '❌'}")
