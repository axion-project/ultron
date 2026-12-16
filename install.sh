#!/data/data/com.termux/files/usr/bin/bash
# ~/.ultron/install.sh
set -e
DIR=~/.ultron

echo "🔧 Installing Ultron dependencies..."

# Python deps
pkg install -y python nodejs-lts git 2>/dev/null
pip install -U pip uv
uv pip install fastapi uvicorn httpx python-dotenv websockets

# Make CLI executable
chmod +x "$DIR/cli.py"

# Symlink CLI to PATH
ln -sf "$DIR/cli.py" "$PREFIX/bin/ultron"

# Wake lock for background operation
pkg install -y termux-api 2>/dev/null
grep -q 'termux-wake-lock' ~/.bashrc || echo 'termux-wake-lock' >> ~/.bashrc

echo ""
echo "✅ Install complete!"
echo ""
echo "📝 Next steps:"
echo "   1. Add your keys to ~/.ultron/secrets.env"
echo "   2. Run: ultron start"
echo "   3. Open Chrome → http://localhost:8250"
echo "   4. Menu → 'Add to Home Screen' for full-screen PWA"
echo ""
echo "🎙 Push-to-talk: Hold the mic button, speak, release"
echo "🔊 Tap any assistant message to hear it spoken"