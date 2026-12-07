# Show the status of the scanner and web services
status:
    sudo systemctl status home-monitor-scanner home-monitor-web --no-pager

# Install or update the monitor on the Pi
deploy:
    sudo bash deployment/install.sh "$(command -v uv)"

# Restart the scanner and web services
restart:
    sudo systemctl restart home-monitor-scanner home-monitor-web

# Stop the scanner and web services until manually restarted or the Pi reboots
stop:
    sudo systemctl stop home-monitor-scanner home-monitor-web
