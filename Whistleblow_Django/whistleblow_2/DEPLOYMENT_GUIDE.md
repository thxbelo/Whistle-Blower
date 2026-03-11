# Whistleblower System Deployment Guide
## Deploying to www.whistleblower.citybyo.co.zw

---

## Prerequisites

- Ubuntu 20.04/22.04 LTS Server (or similar Linux distribution)
- Root or sudo access to the server
- Domain name: `whistleblower.citybyo.co.zw` pointing to server IP
- Minimum 2GB RAM, 2 CPU cores, 20GB disk space

---

## Step 1: Server Initial Setup

### 1.1 Update System Packages
```bash
sudo apt update && sudo apt upgrade -y
```

### 1.2 Install System Dependencies
```bash
sudo apt install -y python3.11 python3.11-venv python3-pip postgresql postgresql-contrib nginx git curl supervisor
```

### 1.3 Create Deployment User
```bash
sudo adduser whistleblower
sudo usermod -aG sudo whistleblower
su - whistleblower
```

---

## Step 2: PostgreSQL Database Setup

### 2.1 Create Database and User
```bash
sudo -u postgres psql
```

In PostgreSQL shell:
```sql
CREATE DATABASE whistleblower_db;
CREATE USER whistleblower_user WITH PASSWORD 'YourSecurePassword123!';
ALTER ROLE whistleblower_user SET client_encoding TO 'utf8';
ALTER ROLE whistleblower_user SET default_transaction_isolation TO 'read committed';
ALTER ROLE whistleblower_user SET timezone TO 'Africa/Harare';
GRANT ALL PRIVILEGES ON DATABASE whistleblower_db TO whistleblower_user;
\q
```

### 2.2 Configure PostgreSQL for Remote Connections (if needed)
```bash
sudo nano /etc/postgresql/14/main/postgresql.conf
```
Change: `listen_addresses = 'localhost'`

```bash
sudo nano /etc/postgresql/14/main/pg_hba.conf
```
Add: `host    whistleblower_db    whistleblower_user    127.0.0.1/32    md5`

```bash
sudo systemctl restart postgresql
```

---

## Step 3: Application Setup

### 3.1 Create Project Directory
```bash
sudo mkdir -p /var/www/whistleblower
sudo chown whistleblower:whistleblower /var/www/whistleblower
cd /var/www/whistleblower
```

### 3.2 Upload Your Project Files
Upload your project using one of these methods:

**Option A: Using Git (Recommended)**
```bash
git clone YOUR_REPOSITORY_URL .
# or if you have the code locally, use rsync/scp
```

**Option B: Using SCP from your local machine**
```bash
# Run this on your LOCAL machine (Windows PowerShell)
scp -r "c:\Users\dell\Desktop\Most recent backup\Whistleblow_Django\whistleblow_2\*" whistleblower@YOUR_SERVER_IP:/var/www/whistleblower/
```

### 3.3 Create Virtual Environment
```bash
cd /var/www/whistleblower
python3.11 -m venv venv
source venv/bin/activate
```

### 3.4 Install Python Dependencies
```bash
pip install --upgrade pip
pip install django gunicorn psycopg2-binary pillow python-dotenv django-redis redis whitenoise
```

---

## Step 4: Django Configuration

### 4.1 Create Environment Variables File
```bash
nano /var/www/whistleblower/.env
```

Add the following content:
```env
# Django Settings
SECRET_KEY='your-super-secret-key-here-generate-a-new-one'
DEBUG=False
ALLOWED_HOSTS=whistleblower.citybyo.co.zw,www.whistleblower.citybyo.co.zw

# Database Configuration
DB_NAME=whistleblower_db
DB_USER=whistleblower_user
DB_PASSWORD=YourSecurePassword123!
DB_HOST=localhost
DB_PORT=5432

# Redis Cache (if using)
REDIS_URL=redis://127.0.0.1:6379/1

# Email Configuration (for notifications)
EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=587
EMAIL_USE_TLS=True
EMAIL_HOST_USER=your-email@citybyo.co.zw
EMAIL_HOST_PASSWORD=your-email-password

# Security Settings
CSRF_COOKIE_SECURE=True
SESSION_COOKIE_SECURE=True
SECURE_SSL_REDIRECT=True
```

### 4.2 Update settings.py for Production
```bash
nano /var/www/whistleblower/whistleblow_2/settings.py
```

Add at the top:
```python
import os
from dotenv import load_dotenv

load_dotenv()
```

Update these settings:
```python
SECRET_KEY = os.getenv('SECRET_KEY')
DEBUG = os.getenv('DEBUG', 'False') == 'True'
ALLOWED_HOSTS = os.getenv('ALLOWED_HOSTS', '').split(',')

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': os.getenv('DB_NAME'),
        'USER': os.getenv('DB_USER'),
        'PASSWORD': os.getenv('DB_PASSWORD'),
        'HOST': os.getenv('DB_HOST', 'localhost'),
        'PORT': os.getenv('DB_PORT', '5432'),
    }
}

# Static files configuration
STATIC_URL = '/static/'
STATIC_ROOT = os.path.join(BASE_DIR, 'staticfiles')
STATICFILES_STORAGE = 'whitenoise.storage.CompressedManifestStaticFilesStorage'

# Media files configuration
MEDIA_URL = '/media/'
MEDIA_ROOT = os.path.join(BASE_DIR, 'media')

# Security settings for production
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_SECURE = True
SECURE_SSL_REDIRECT = True
SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'

# Cache configuration (optional but recommended)
CACHES = {
    'default': {
        'BACKEND': 'django_redis.cache.RedisCache',
        'LOCATION': os.getenv('REDIS_URL', 'redis://127.0.0.1:6379/1'),
        'OPTIONS': {
            'CLIENT_CLASS': 'django_redis.client.DefaultClient',
        }
    }
}
```

Add Whitenoise to MIDDLEWARE (after SecurityMiddleware):
```python
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',  # Add this
    # ... rest of middleware
]
```

### 4.3 Collect Static Files
```bash
cd /var/www/whistleblower
source venv/bin/activate
python manage.py collectstatic --noinput
```

### 4.4 Run Database Migrations
```bash
python manage.py migrate
```

### 4.5 Create Superuser
```bash
python manage.py createsuperuser
```

---

## Step 5: Gunicorn Configuration

### 5.1 Test Gunicorn
```bash
cd /var/www/whistleblower
gunicorn --bind 0.0.0.0:8000 whistleblow_2.wsgi:application
```
Press Ctrl+C to stop after testing.

### 5.2 Create Gunicorn Socket File
```bash
sudo nano /etc/systemd/system/gunicorn.socket
```

Add:
```ini
[Unit]
Description=gunicorn socket

[Socket]
ListenStream=/run/gunicorn.sock

[Install]
WantedBy=sockets.target
```

### 5.3 Create Gunicorn Service File
```bash
sudo nano /etc/systemd/system/gunicorn.service
```

Add:
```ini
[Unit]
Description=gunicorn daemon for Whistleblower System
Requires=gunicorn.socket
After=network.target

[Service]
Type=notify
User=whistleblower
Group=www-data
WorkingDirectory=/var/www/whistleblower
Environment="PATH=/var/www/whistleblower/venv/bin"
ExecStart=/var/www/whistleblower/venv/bin/gunicorn \
          --workers 3 \
          --bind unix:/run/gunicorn.sock \
          --timeout 120 \
          --access-logfile /var/log/gunicorn/access.log \
          --error-logfile /var/log/gunicorn/error.log \
          whistleblow_2.wsgi:application

[Install]
WantedBy=multi-user.target
```

### 5.4 Create Log Directory
```bash
sudo mkdir -p /var/log/gunicorn
sudo chown whistleblower:www-data /var/log/gunicorn
```

### 5.5 Start Gunicorn
```bash
sudo systemctl start gunicorn.socket
sudo systemctl enable gunicorn.socket
sudo systemctl status gunicorn.socket
```

---

## Step 6: Nginx Configuration

### 6.1 Create Nginx Site Configuration
```bash
sudo nano /etc/nginx/sites-available/whistleblower
```

Add:
```nginx
upstream whistleblower_app {
    server unix:/run/gunicorn.sock fail_timeout=0;
}

server {
    listen 80;
    server_name whistleblower.citybyo.co.zw www.whistleblower.citybyo.co.zw;

    client_max_body_size 100M;

    # Logging
    access_log /var/log/nginx/whistleblower_access.log;
    error_log /var/log/nginx/whistleblower_error.log;

    # Static files
    location /static/ {
        alias /var/www/whistleblower/staticfiles/;
        expires 30d;
        add_header Cache-Control "public, immutable";
    }

    # Media files
    location /media/ {
        alias /var/www/whistleblower/media/;
        expires 7d;
        add_header Cache-Control "public";
    }

    # Main application
    location / {
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Host $http_host;
        proxy_redirect off;
        proxy_buffering off;
        proxy_pass http://whistleblower_app;
    }
}
```

### 6.2 Enable Site
```bash
sudo ln -s /etc/nginx/sites-available/whistleblower /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl restart nginx
```

---

## Step 7: SSL Certificate Setup (HTTPS)

### 7.1 Install Certbot
```bash
sudo apt install -y certbot python3-certbot-nginx
```

### 7.2 Obtain SSL Certificate
```bash
sudo certbot --nginx -d whistleblower.citybyo.co.zw -d www.whistleblower.citybyo.co.zw
```

Follow the prompts:
- Enter email address for urgent renewal notices
- Agree to terms of service
- Choose to redirect HTTP to HTTPS (option 2)

### 7.3 Test Auto-Renewal
```bash
sudo certbot renew --dry-run
```

---

## Step 8: Redis Setup (for Caching - Optional but Recommended)

```bash
sudo apt install -y redis-server
sudo systemctl enable redis-server
sudo systemctl start redis-server
```

Test Redis:
```bash
redis-cli ping
# Should return: PONG
```

---

## Step 9: Firewall Configuration

```bash
sudo ufw allow 22/tcp    # SSH
sudo ufw allow 80/tcp    # HTTP
sudo ufw allow 443/tcp   # HTTPS
sudo ufw enable
sudo ufw status
```

---

## Step 10: Final Steps

### 10.1 Set Correct Permissions
```bash
sudo chown -R whistleblower:www-data /var/www/whistleblower
sudo chmod -R 755 /var/www/whistleblower
sudo chmod -R 775 /var/www/whistleblower/media
```

### 10.2 Restart All Services
```bash
sudo systemctl restart gunicorn
sudo systemctl restart nginx
sudo systemctl restart redis-server
```

### 10.3 Check Service Status
```bash
sudo systemctl status gunicorn
sudo systemctl status nginx
sudo systemctl status postgresql
```

---

## Step 11: Testing

### 11.1 Access Your Site
Visit: `https://whistleblower.citybyo.co.zw`

### 11.2 Admin Panel
Visit: `https://whistleblower.citybyo.co.zw/admin`

### 11.3 Check Logs
```bash
# Gunicorn logs
sudo tail -f /var/log/gunicorn/error.log

# Nginx logs
sudo tail -f /var/log/nginx/whistleblower_error.log

# Django logs (if configured)
tail -f /var/www/whistleblower/logs/django.log
```

---

## Step 12: Scheduled Tasks (Cron Jobs)

### 12.1 Cache Warming (Optional)
Create a management command to warm cache and schedule it:

```bash
crontab -e
```

Add:
```cron
# Warm cache every 6 hours
0 */6 * * * cd /var/www/whistleblower && /var/www/whistleblower/venv/bin/python manage.py warm_cache

# Clear old sessions weekly
0 2 * * 0 cd /var/www/whistleblower && /var/www/whistleblower/venv/bin/python manage.py clearsessions
```

---

## Step 13: Monitoring & Maintenance

### 13.1 Setup Log Rotation
```bash
sudo nano /etc/logrotate.d/whistleblower
```

Add:
```
/var/log/gunicorn/*.log {
    daily
    missingok
    rotate 14
    compress
    delaycompress
    notifempty
    create 0640 whistleblower www-data
    sharedscripts
    postrotate
        systemctl reload gunicorn
    endscript
}

/var/log/nginx/whistleblower*.log {
    daily
    missingok
    rotate 14
    compress
    delaycompress
    notifempty
    create 0640 www-data www-data
    sharedscripts
    postrotate
        systemctl reload nginx
    endscript
}
```

### 13.2 Database Backups
Create backup script:
```bash
nano /var/www/whistleblower/backup.sh
```

Add:
```bash
#!/bin/bash
BACKUP_DIR="/var/backups/whistleblower"
DATE=$(date +%Y%m%d_%H%M%S)

mkdir -p $BACKUP_DIR

# Backup database
pg_dump -U whistleblower_user whistleblower_db | gzip > $BACKUP_DIR/db_$DATE.sql.gz

# Backup media files
tar -czf $BACKUP_DIR/media_$DATE.tar.gz /var/www/whistleblower/media/

# Keep only last 30 days of backups
find $BACKUP_DIR -name "*.gz" -mtime +30 -delete

echo "Backup completed: $DATE"
```

Make executable and schedule:
```bash
chmod +x /var/www/whistleblower/backup.sh
crontab -e
```

Add:
```cron
# Daily backup at 2 AM
0 2 * * * /var/www/whistleblower/backup.sh >> /var/log/whistleblower_backup.log 2>&1
```

---

## Troubleshooting

### Issue: 502 Bad Gateway
```bash
# Check Gunicorn is running
sudo systemctl status gunicorn

# Check socket file exists
ls -la /run/gunicorn.sock

# Check permissions
sudo chown whistleblower:www-data /run/gunicorn.sock

# Restart services
sudo systemctl restart gunicorn
sudo systemctl restart nginx
```

### Issue: Static Files Not Loading
```bash
# Recollect static files
cd /var/www/whistleblower
source venv/bin/activate
python manage.py collectstatic --clear --noinput

# Check Nginx can access static files
sudo chmod -R 755 /var/www/whistleblower/staticfiles/
```

### Issue: Database Connection Error
```bash
# Check PostgreSQL is running
sudo systemctl status postgresql

# Test database connection
psql -U whistleblower_user -d whistleblower_db -h localhost
```

### View Application Logs
```bash
# Real-time Gunicorn logs
sudo journalctl -u gunicorn -f

# Real-time Nginx logs
sudo tail -f /var/log/nginx/whistleblower_error.log
```

---

## Security Checklist

- [ ] Change default SECRET_KEY in .env
- [ ] Set DEBUG=False in production
- [ ] Configure ALLOWED_HOSTS correctly
- [ ] Enable SSL/HTTPS with valid certificate
- [ ] Set secure cookie flags (CSRF_COOKIE_SECURE, SESSION_COOKIE_SECURE)
- [ ] Enable firewall (ufw)
- [ ] Use strong database passwords
- [ ] Restrict database access to localhost only
- [ ] Set up regular database backups
- [ ] Configure log rotation
- [ ] Keep system packages updated
- [ ] Monitor application logs regularly
- [ ] Use environment variables for sensitive data
- [ ] Disable directory listing in Nginx
- [ ] Set appropriate file permissions

---

## Quick Reference Commands

```bash
# Restart application after code changes
sudo systemctl restart gunicorn

# View logs
sudo journalctl -u gunicorn -f
sudo tail -f /var/log/nginx/whistleblower_error.log

# Run Django management commands
cd /var/www/whistleblower
source venv/bin/activate
python manage.py <command>

# Update code from repository
cd /var/www/whistleblower
git pull origin main
source venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py collectstatic --noinput
sudo systemctl restart gunicorn

# Check service status
sudo systemctl status gunicorn
sudo systemctl status nginx
sudo systemctl status postgresql
sudo systemctl status redis-server
```

---

## Support

For issues or questions:
- Check logs in `/var/log/gunicorn/` and `/var/log/nginx/`
- Review Django debug logs
- Check system journal: `sudo journalctl -xe`

---

**Deployment Complete!**

Your Whistleblower System should now be live at: `https://whistleblower.citybyo.co.zw`
