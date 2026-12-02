# Instagram + TikTok Telegram Bot

A standalone Pyrogram bot built around the existing `social_dl.py` downloader
engine. It keeps the same download and media-delivery behaviour, including
Instagram reels/posts, TikTok videos/photo slideshows and the post music.

## Features

- Automatic Instagram and TikTok link detection in private chats and groups.
- Instagram `instagram.com/share/...` links are resolved to the original post
  before downloading.
- Videos, photos, reels, carousels and TikTok photo slideshows.
- Music/audio sent after the media when the post provides it.
- Private and group `/start` messages with **Support** and **Updates** buttons.
- MongoDB storage for every user who starts the bot and every group where the
  bot is present, using the same simple `users` / `chats` collection layout as
  AnonXMusic.
- Owner-only `/broadcast` command that copies a replied message (or sends text)
  to all stored users and groups.
- Logger group messages when a user starts the bot and when the bot is added to
  or removed from a group.
- Shared caption formatter: 500-character limit, `...` on truncation, and
  `via @ActualBotUsername` appended outside the limit.

## Project structure

```
insta-tiktok-bot/
├── bot.py                 # entrypoint
├── config.py              # .env loader and validation
├── database.py            # MongoDB users/chats storage
├── social_dl.py           # existing downloader engine (unchanged API)
├── plugins/
│   ├── start.py           # /start and /help messages
│   ├── social.py          # automatic link detection and delivery
│   ├── group_events.py    # bot added/removed logger events
│   └── broadcast.py       # owner /broadcast
├── utils/
│   ├── captions.py        # 500-character + branding formatter
│   ├── logs.py            # logger group text helpers
│   └── messages.py        # start texts and inline keyboard
├── tests/
├── requirements.txt
├── .env.example
├── Dockerfile
└── docker-compose.yml
```

## Requirements

- Python 3.10+
- MongoDB Atlas or a local MongoDB 6/7
- `ffmpeg` and `ffprobe`
- A Telegram bot token from [@BotFather](https://t.me/BotFather)

## Setup

```bash
cd /root/insta-tiktok-bot
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
sudo apt update && sudo apt install -y ffmpeg
cp .env.example .env
nano .env
```

Fill these values in `.env`:

| Variable | Meaning |
| --- | --- |
| `API_ID`, `API_HASH` | Telegram API credentials |
| `BOT_TOKEN` | Bot token from BotFather |
| `MONGO_URL` | MongoDB Atlas SRV URI (or a local `mongodb://` URI) |
| `MONGO_DB` | Database name, default `insta_tiktok_bot` |
| `OWNER_ID` | Numeric Telegram ID allowed to run `/broadcast` |
| `LOGGER_ID` | Group ID where user/group events are logged |
| `SUPPORT_CHAT` | Support group URL for the Support button |
| `SUPPORT_CHANNEL` | Updates channel URL for the Updates button |

For MongoDB Atlas, create a database user and whitelist the server IP in
**Network Access**, then paste the SRV URI into `MONGO_URL`. For a local
server, start `mongod` first. Then run:

```bash
python bot.py
```

The bot checks the database connection, starts Pyrogram, sends a startup
message to the logger group and then waits for updates.

### BotFather settings

For group link detection, either:

1. `/mybots` -> your bot -> **Bot Settings** -> **Group Privacy** -> **Turn off**,
   then remove and re-add the bot to the group; or
2. make the bot a group administrator.

Private chats work without this setting.

## /start messages

Private chat:

```text
Hey, welcome!

You can send me any Instagram or TikTok link and I'll get the media for you. Reels, posts, photos or videos just share the link and I'll send it right here.

You don't need to do anything else. Just send a link to get started.
```

Group (also sent when the bot is added):

```text
Hey everyone!

I'm here to download Instagram and TikTok media. Whenever someone shares a link, I'll try to fetch the video or photo and send it here.

No need to tag or mention me. Just share the link and I'll take care of the rest.
```

Both messages use the same inline keyboard:

- **Support** -> `SUPPORT_CHAT`
- **Updates** -> `SUPPORT_CHANNEL`

`/help` is an alias for `/start`.

## Caption formatting

All Instagram and TikTok captions use `utils/captions.py`:

- The original caption is preserved up to 500 characters.
- Longer captions are truncated to 500 characters with `...` at the end.
- A blank line and `via @ActualBotUsername` follow the caption.
- The username comes from the logged-in bot (`Client.me.username` / `getMe`),
  not from a hardcoded value.
- The username is outside the 500-character limit.
- Empty captions still receive the branding line.
- A branding line already present in the source caption is not duplicated.

## Logger group

The bot sends plain-text logger messages for:

- every private `/start` (with `New user: Yes/No`);
- the bot being added to a group (title, ID, username, link, added by);
- the bot being removed from a group (title, ID, username, link, removed by).

Set `LOGGER_ID` to the group ID. The bot must be able to send messages there.

## Broadcast

Owner only:

```text
/broadcast
```

Reply to the message you want to send to every user and group. You can also
send plain text:

```text
/broadcast New update is live
```

The bot sends to all IDs in the `users` and `chats` MongoDB collections, rate
limits the loop, retries after FloodWait, and reports success/failure counts.
If some targets fail, it sends a `txt` failure report.

## MongoDB layout

```text
users:
  _id: 123456789
  joined_at: ISODate(...)
  first_name: "Name"
  username: "username"

chats:
  _id: -1001234567890
  added_at: ISODate(...)
  title: "Group title"
  username: "groupusername"
```

The integer `_id` is the only field required for broadcasting. Both collections
are loaded into memory on startup and kept in sync as users/groups are added or
removed.

## Docker

```bash
cp .env.example .env
# edit .env, then:
docker compose up -d --build
```

`docker-compose.yml` only builds the bot and reads `.env`; it does not start
MongoDB. Set `MONGO_URL` to your Atlas SRV URI or another reachable MongoDB
server.

## systemd example

```ini
[Unit]
Description=Instagram TikTok Telegram bot
After=network.target mongod.service

[Service]
Type=simple
User=root
WorkingDirectory=/root/insta-tiktok-bot
EnvironmentFile=/root/insta-tiktok-bot/.env
ExecStart=/root/insta-tiktok-bot/.venv/bin/python /root/insta-tiktok-bot/bot.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

## Tests

```bash
pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
```

The tests cover the 500-character caption rule, empty/short/long captions,
duplicate branding, start texts/keyboards and the MongoDB users/chats methods.
