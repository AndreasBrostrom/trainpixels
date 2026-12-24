#!/bin/bash

# TrainPixels Systemd Service Builder
# This script creates systemd service files for TrainPixels components

set -e

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

usage() {
    echo "Usage: $(basename "$0") [controller|main|controlcenter|master]"
    echo "Create the systemd service files. Asks where: /etc/systemd/system (needs root) or ./services."
    echo "  controller    - only the numpad controller service (main_controller.py)"
    echo "  main          - only the main application service (main.py)"
    echo "  controlcenter - only the control center service (main_controlcenter.py)"
    echo "  master        - only the master service (controls all other services)"
    echo "  (no args)     - all services"
    echo "  -h, --help    - show this help"
}

case "${1:-}" in
    -h|--help) usage; exit ;;
    ""|controller|main|controlcenter|master) ;;
    *) usage; exit 1 ;;
esac

# Get script directory and project root
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
CURRENT_USER="${SUDO_USER:-$USER}"
CURRENT_USER_HOME=$(eval echo "~$CURRENT_USER")

echo -e "${BLUE}=== TrainPixels Systemd Service Builder ===${NC}"
echo "Project root: $PROJECT_ROOT"
echo "Current user: $CURRENT_USER"
echo "User home: $CURRENT_USER_HOME"
echo

# Ask user where to create services
echo -e "${YELLOW}Where would you like to create the systemd service files?${NC}"
echo "1) System directory (/etc/systemd/system/) - requires root"
echo "2) Project directory (./services/) - no root needed"
echo
read -p "Choose option (1 or 2): " install_choice

case "$install_choice" in
    1)
        SERVICE_DIR="/etc/systemd/system"
        if [[ $EUID -ne 0 ]]; then
           echo -e "${RED}System directory requires root privileges${NC}"
           echo "Please run: sudo $0"
           exit 1
        fi
        echo -e "${GREEN}Creating services in system directory${NC}"
        ;;
    2)
        SERVICE_DIR="$PROJECT_ROOT/services"
        mkdir -p "$SERVICE_DIR"
        echo -e "${GREEN}Creating services in project directory: $SERVICE_DIR${NC}"
        ;;
    *)
        echo -e "${RED}Invalid choice. Exiting.${NC}"
        exit 1
        ;;
esac
echo

# Write the unit of one component. Extra [Service] environment lines are read from stdin.
# create_service <name> <description> <start script> <user> <group> <restart sec> <ordering lines> [exec prefix]
create_service() {
    local service_name="$1" description="$2" start_script="$PROJECT_ROOT/$3"
    local user="$4" group="$5" restart_sec="$6" ordering="$7" exec_prefix="$8"
    local service_file="$SERVICE_DIR/${service_name}.service"

    echo -e "${YELLOW}Creating $service_name service...${NC}"
    if [[ ! -f "$start_script" ]]; then
        echo -e "${RED}ERROR: Start script not found at $start_script${NC}"
        return 1
    fi
    chmod +x "$start_script"

    local environment
    environment="$(cat)"
    cat > "$service_file" << EOF
[Unit]
Description=$description
Documentation=https://github.com/AndreasBrostrom/trainpixels
$ordering

[Service]
Type=simple
User=$user
Group=$group
ExecStart=$exec_prefix$start_script
WorkingDirectory=$PROJECT_ROOT
Restart=always
RestartSec=$restart_sec
StandardOutput=journal
StandardError=journal

# Environment variables
Environment=PYTHONUNBUFFERED=1
$environment

# Security settings
NoNewPrivileges=true
ProtectSystem=full
ProtectHome=false
ReadWritePaths=$PROJECT_ROOT
ReadWritePaths=$CURRENT_USER_HOME/trainpixels
ReadWritePaths=$CURRENT_USER_HOME/.config/trainpixels
ReadWritePaths=$CURRENT_USER_HOME/.cache/trainpixels
ReadWritePaths=$CURRENT_USER_HOME/Desktop
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF
    echo -e "${GREEN}✓ Created $service_file${NC}"
}

# Ordering of the two input services: both start before the main application
INPUT_ORDERING="After=multi-user.target
Wants=multi-user.target
PartOf=trainpixels.service
Before=trainpixels-main.service"

create_controller_service() {
    create_service trainpixels-controller "TrainPixels Numpad Controller" start-controller.sh \
        root input 5 "$INPUT_ORDERING" <<< "Environment=SUDO_USER=$CURRENT_USER"
}

create_controlcenter_service() {
    create_service trainpixels-controlcenter "TrainPixels Control Center" start-controlcenter.sh \
        root root 10 "$INPUT_ORDERING" "/bin/bash " <<< "Environment=SUDO_USER=$CURRENT_USER"
}

create_main_service() {
    local ordering="After=multi-user.target trainpixels-controller.service trainpixels-controlcenter.service
Wants=multi-user.target
PartOf=trainpixels.service"
    create_service trainpixels-main "TrainPixels Main Application" start.sh \
        "$CURRENT_USER" "$CURRENT_USER" 10 "$ordering" <<< "Environment=HOME=$CURRENT_USER_HOME
Environment=USER=$CURRENT_USER"
}

# Function to create TrainPixels Master service (manages all services)
create_master_service() {
    local service_name="trainpixels"
    local service_file="$SERVICE_DIR/${service_name}.service"
    
    echo -e "${YELLOW}Creating $service_name master service...${NC}"
    
    # Create the service file
    cat > "$service_file" << EOF
[Unit]
Description=TrainPixels Master Service
Documentation=https://github.com/AndreasBrostrom/trainpixels
After=multi-user.target
Wants=multi-user.target

# Require and order the child services
Requires=trainpixels-controller.service trainpixels-controlcenter.service trainpixels-main.service
After=trainpixels-controller.service trainpixels-controlcenter.service
Before=trainpixels-main.service

[Service]
Type=oneshot
RemainAfterExit=yes
User=root
Group=root
WorkingDirectory=$PROJECT_ROOT

# Start services in proper order: controller and controlcenter first, then main
ExecStart=/usr/bin/bash -c 'systemctl start trainpixels-controller trainpixels-controlcenter && systemctl start trainpixels-main'

# Stop all TrainPixels services in reverse order
ExecStop=/usr/bin/bash -c 'systemctl stop trainpixels-main && systemctl stop trainpixels-controlcenter trainpixels-controller'

# Reload all TrainPixels services
ExecReload=/usr/bin/bash -c 'systemctl reload-or-restart trainpixels-controller trainpixels-controlcenter && systemctl reload-or-restart trainpixels-main'

StandardOutput=journal
StandardError=journal

# Environment variables
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
EOF

    echo -e "${GREEN}✓ Created $service_file${NC}"
    return 0
}

# Main execution
main() {
    echo -e "${BLUE}Creating systemd services...${NC}"
    
    create_controller_service
    create_main_service
    create_controlcenter_service
    create_master_service

    echo
    echo -e "${GREEN}=== Service Files Created ===${NC}"
    echo
    echo "Service files location: $SERVICE_DIR"
    echo "  • trainpixels.service               - Master service (controls all other services)"
    echo "  • trainpixels-controller.service    - Numpad input controller (main_controller.py)"
    echo "  • trainpixels-main.service          - Main TrainPixels application (main.py)"
    echo "  • trainpixels-controlcenter.service - Control center (main_controlcenter.py)"
    echo
    echo -e "${BLUE}Available Python Scripts:${NC}"
    echo "  • src/main_controller.py    - Captures numpad input and writes to cache"
    echo "  • src/main.py               - Main TrainPixels application logic"
    echo "  • src/main_controlcenter.py - Reads cache and manages services via systemctl"
    echo
    
    local ctl="sudo systemctl" journal="sudo journalctl"
    if [[ "$SERVICE_DIR" == "/etc/systemd/system" ]]; then
        echo "Services are ready to use:"
        echo "  sudo systemctl daemon-reload"
        echo "  sudo systemctl enable --now trainpixels"
    else
        ctl="systemctl --user" journal="journalctl --user"
        echo "To install services manually:"
        echo "  sudo cp $SERVICE_DIR/*.service /etc/systemd/system/"
        echo "  sudo systemctl daemon-reload"
        echo "  sudo systemctl enable --now trainpixels"
        echo
        echo "Or use as user services:"
        echo "  mkdir -p ~/.config/systemd/user"
        echo "  cp $SERVICE_DIR/*.service ~/.config/systemd/user/"
        echo "  systemctl --user daemon-reload"
        echo "  systemctl --user enable --now trainpixels"
    fi
    echo
    echo -e "${BLUE}Service Commands:${NC}"
    echo "  $ctl start trainpixels      - start all services in proper order"
    echo "  $ctl stop trainpixels       - stop all services"
    echo "  $ctl restart trainpixels    - restart all services"
    echo "  $ctl enable trainpixels     - auto-start at boot"
    echo "  $ctl status trainpixels     - check status"
    echo "  $journal -u trainpixels -f  - follow logs"
    echo
    echo -e "${BLUE}Control Center Commands (numpad, then ENTER):${NC}"
    echo "  *   restart all services"
    echo "  **  reboot system"
    echo "  <code>  send a train off from that station (code in network.json)"
    echo "  + -     all trains faster / slower"
    echo "  / +- -+ normal speed"
    echo "  999     random colours on both strips for a while, then reset the board; again to stop"
}

# Create what was asked for (the argument was checked at the top)
case "${1:-}" in
    controller|main|controlcenter|master)
        "create_${1}_service"
        ;;
    "")
        main
        ;;
esac
