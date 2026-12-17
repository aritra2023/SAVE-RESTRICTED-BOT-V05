# devgagan
# Note if you are trying to deploy on vps then directly fill values in ("")

from os import getenv

# VPS --- FILL COOKIES 🍪 in """ ... """ 

INST_COOKIES = """
# wtite up here insta cookies
"""

YTUB_COOKIES = """
# write here yt cookies
"""

API_ID = int(getenv("API_ID", "30426948"))
API_HASH = getenv("API_HASH", "3c593712b23473c0759eaf076737df1c")
BOT_TOKEN = getenv("BOT_TOKEN", "9004372234:AAGdfUuMP5bv03N7xgHVOcEM8NL4uQE3Axo")
OWNER_ID = list(map(int, getenv("OWNER_ID", "8941963117").split()))
MONGO_DB = getenv("MONGO_DB", "mongodb+srv://filestorebot:filestorebot@filestorebot.4y0pzna.mongodb.net/?appName=filestorebot")
LOG_GROUP = getenv("LOG_GROUP", "-1005999337420")
CHANNEL_ID = int(getenv("CHANNEL_ID", "-1004454136993"))
FREEMIUM_LIMIT = int(getenv("FREEMIUM_LIMIT", "0"))
PREMIUM_LIMIT = int(getenv("PREMIUM_LIMIT", "100000"))
WEBSITE_URL = getenv("WEBSITE_URL", "nanolinks.in")
AD_API = getenv("AD_API", "7f3c70d412c1f3e04e6e248c0bc0c94199d3ac33")
STRING = getenv("STRING", None)
YT_COOKIES = getenv("YT_COOKIES", YTUB_COOKIES)
DEFAULT_SESSION = getenv("DEFAUL_SESSION", None)  # added old method of invite link joining
INSTA_COOKIES = getenv("INSTA_COOKIES", INST_COOKIES)
