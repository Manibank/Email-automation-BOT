#!/bin/bash
# Medical Clinic Email Outreach Bot Launcher for macOS / Linux

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" >/dev/null 2>&1 && pwd )"
cd "$DIR"

echo "================================================================"
echo "      B2B Medical Clinic Email Outreach Bot (macOS/Linux)       "
echo "================================================================"
echo ""

# Check Python
if command -v python3 &>/dev/null; then
    PY_CMD="python3"
elif command -v python &>/dev/null; then
    PY_CMD="python"
else
    echo "[ERROR] Python 3 is not installed or not in PATH."
    echo "Please install Python 3.10+ from https://www.python.org"
    read -p "Press Enter to exit..."
    exit 1
fi

# Install dependencies if not already done
if [ ! -f ".installed" ]; then
    echo "[INFO] First run: installing dependencies..."
    $PY_CMD -m pip install -r requirements.txt
    if [ $? -eq 0 ]; then
        touch .installed
        echo "[INFO] Dependencies installed successfully."
    fi
    echo ""
fi

while true; do
    echo "Please select an option:"
    echo "  [1] Start Bot (Normal Sending Mode)"
    echo "  [2] Dry Run (Preview emails without sending)"
    echo "  [3] Send Test Email (Send 1 sample to your email)"
    echo "  [4] Check Replies and Generate Report Only"
    echo "  [5] Exit"
    echo ""
    read -p "Enter choice [1-5] (Default: 1): " choice
    choice=${choice:-1}

    case "$choice" in
        1)
            echo ""
            echo "[INFO] Starting live outreach..."
            $PY_CMD email_bot.py
            echo ""
            read -p "Press Enter to return to menu..."
            ;;
        2)
            echo ""
            echo "[INFO] Starting dry-run preview..."
            $PY_CMD email_bot.py --dry-run
            echo ""
            read -p "Press Enter to return to menu..."
            ;;
        3)
            echo ""
            read -p "Enter destination email address: " test_email
            if [ -n "$test_email" ]; then
                echo "[INFO] Sending test email to $test_email..."
                $PY_CMD email_bot.py --test-to "$test_email"
            fi
            echo ""
            read -p "Press Enter to return to menu..."
            ;;
        4)
            echo ""
            echo "[INFO] Checking replies and generating report..."
            $PY_CMD email_bot.py --check-replies
            echo ""
            read -p "Press Enter to return to menu..."
            ;;
        5)
            exit 0
            ;;
        *)
            echo "Invalid selection."
            ;;
    esac
    echo ""
done
