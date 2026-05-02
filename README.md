# VPN Seller Telegram Bot

<p align="center">
  <b>Production-ready Telegram bot for VPN subscription sales, renewal, x-ui automation, and admin service management.</b>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12-blue?style=for-the-badge&logo=python" />
  <img src="https://img.shields.io/badge/Aiogram-3.x-2CA5E0?style=for-the-badge&logo=telegram" />
  <img src="https://img.shields.io/badge/SQLite-Database-003B57?style=for-the-badge&logo=sqlite" />
  <img src="https://img.shields.io/badge/Linux-systemd-FCC624?style=for-the-badge&logo=linux" />
  <img src="https://img.shields.io/badge/Security-UFW%20%2B%20Fail2Ban-red?style=for-the-badge" />
</p>

---

## Overview

**VPN Seller Telegram Bot** is a production-ready Telegram bot built with **Python** and **Aiogram 3** for selling, renewing, and managing VPN subscriptions through an **x-ui panel**.

The project covers the full lifecycle of a real VPN subscription business:

- User onboarding
- Subscription purchase
- Payment receipt upload
- Admin approval flow
- Automatic VPN client provisioning in x-ui
- Trial account creation
- Renewal without duplicate clients
- Usage display
- Direct config delivery
- Admin service management
- Linux deployment with systemd
- Server hardening with UFW and Fail2Ban

This project was built and deployed on a real Linux server as a backend automation and DevOps-focused Telegram bot.

---

## Key Features

### User Side

- Start menu with clean Telegram keyboard UI
- Forced channel join support
- Subscription purchase flow
- Payment receipt upload
- Automatic service activation after admin approval
- Trial account flow
- User service dashboard
- Real-time usage and remaining volume display
- Direct VLESS config generation
- Subscription link delivery
- Link reset / UUID rotation
- Renewal flow based on existing user services

### Admin Side

- Admin panel inside Telegram
- Pending order list
- Payment receipt review
- Approve or reject orders
- Admin statistics dashboard
- Search services by:
  - Service code
  - Telegram user ID
  - Username
  - x-ui email
- View service details
- Enable / disable services
- Delete services from x-ui and database
- Reset service link
- Get direct config and subscription link

### Infrastructure

- SQLite database
- x-ui API integration
- Systemd service deployment
- Local Telegram API proxy support
- Automated database backup script
- UFW firewall setup
- Fail2Ban SSH protection
- Dedicated Linux user for running the bot

---

## Tech Stack

| Layer | Technology |
|---|---|
| Language | Python 3.12 |
| Telegram Framework | Aiogram 3 |
| Database | SQLite + aiosqlite |
| HTTP Client | httpx |
| VPN Panel | x-ui API |
| Deployment | Linux + systemd |
| Security | UFW + Fail2Ban |
| Proxy Runtime | Xray local proxy |
| Environment Config | python-dotenv |

---

## Architecture

```text
Telegram User
     |
     v
Telegram Bot API
     |
     v
Aiogram Bot
     |
     +----------------------+
     |                      |
     v                      v
SQLite Database        x-ui API
     |                      |
     v                      v
Orders / Users /       VPN Client Creation
Services / Plans       Renewal / Delete / Update
```

For servers where Telegram API is restricted, the bot can use a local HTTP proxy:

```text
Bot Server
   |
   +--> x-ui API: direct connection
   |
   +--> Telegram API: local proxy 127.0.0.1:2082
```

---

## Project Structure

```text
vpn-seller-telegram-bot/
├── bot.py              # Main Telegram bot logic
├── db.py               # SQLite database layer
├── keyboards.py        # User and admin keyboards
├── xui_client.py       # x-ui API client
├── requirements.txt    # Python dependencies
├── .env.example        # Example environment variables
├── .gitignore          # Ignored sensitive/runtime files
├── run.sh              # Start script
├── check.sh            # Syntax and dependency check
├── backup_db.sh        # Database backup script
├── LICENSE
└── README.md
```

---

## Environment Variables

Create a `.env` file based on `.env.example`.

```env
DEBUG=false

BOT_TOKEN=
ADMIN_ID=

TELEGRAM_PROXY=

PAYMENT_CARD_TEXT=

REQUIRED_CHANNEL_ID=
REQUIRED_CHANNEL_URL=
REQUIRED_CHANNEL_TITLE=

XUI_BASE_URL=
XUI_USERNAME=
XUI_PASSWORD=
XUI_WEB_BASE_PATH=
XUI_API_PREFIX=/panel/api/inbounds
XUI_INBOUND_ID=
XUI_SUB_BASE_URL=
XUI_CONFIG_HOST=

SERVICE_CODE_PREFIX=RJ
SERVICE_SELLER_USERNAME=

TEST_VOLUME_MB=50
TEST_PRICE=30000
TEST_DURATION_DAYS=1
```

> Never commit your real `.env` file.

---

## Installation

Clone the repository:

```bash
git clone https://github.com/R4ad/vpn-seller-telegram-bot.git
cd vpn-seller-telegram-bot
```

Create a virtual environment:

```bash
python3 -m venv .venv
```

Install dependencies:

```bash
.venv/bin/python -m pip install -r requirements.txt
```

Create your environment file:

```bash
cp .env.example .env
nano .env
```

Run database initialization through the bot startup or your own initialization flow.

---

## Running the Bot

Run manually:

```bash
./run.sh
```

Or directly:

```bash
.venv/bin/python bot.py
```

Check syntax and dependencies:

```bash
./check.sh
```

---

## Production Deployment

The project is designed to run as a systemd service.

Example service:

```ini
[Unit]
Description=VPN Telegram Bot
After=network-online.target xray-telegram.service
Wants=network-online.target
Requires=xray-telegram.service

[Service]
Type=simple
User=botuser
Group=botuser
WorkingDirectory=/opt/vpn-bot
ExecStart=/opt/vpn-bot/.venv/bin/python /opt/vpn-bot/bot.py
Restart=always
RestartSec=5
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
```

Enable and start:

```bash
sudo systemctl daemon-reload
sudo systemctl enable vpn-bot
sudo systemctl start vpn-bot
```

View logs:

```bash
sudo journalctl -u vpn-bot -f
```

---

## Database Backup

Manual backup:

```bash
./backup_db.sh
```

Example cron job:

```cron
0 4 * * * /opt/vpn-bot/backup_db.sh >> /opt/vpn-bot/backups/backup.log 2>&1
```

---

## Security Practices Used

This project was deployed with basic production hardening:

- Dedicated Linux user for bot execution
- SSH key authentication
- Disabled root SSH login
- Disabled password-based SSH login
- UFW firewall
- x-ui panel access restricted by IP
- Fail2Ban for SSH brute-force protection
- `.env` file permissions hardened
- Automated SQLite backups
- Sensitive files excluded from Git

---

## Screenshots

> Add screenshots here after removing sensitive information.

Recommended screenshots:

```text
docs/screenshots/main-menu.png
docs/screenshots/user-services.png
docs/screenshots/service-details.png
docs/screenshots/admin-panel.png
docs/screenshots/order-review.png
docs/screenshots/admin-service-management.png
```

Example:

```markdown
![Main Menu](docs/screenshots/main-menu.png)
```

Before uploading screenshots, hide:

- Bot token
- User IDs
- Admin IDs
- Payment card info
- Real subscription links
- UUIDs
- Server IP
- x-ui panel URL

---

## Roadmap

- [ ] Web-based admin dashboard
- [ ] PostgreSQL support
- [ ] Docker deployment
- [ ] Multi-panel x-ui support
- [ ] Advanced sales reports
- [ ] Expiration reminder notifications
- [ ] Automatic low-volume alerts
- [ ] Multi-language support
- [ ] Wallet balance system
- [ ] Online payment gateway integration

---

## Disclaimer

This project is for educational and operational automation purposes.  
Use it only in environments where you have permission to manage the infrastructure and services involved.

---

## License

This project is licensed under the MIT License.
