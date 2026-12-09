# Kaggle notebook recipe: Ollama on a free GPU behind a bearer-key proxy + Cloudflare quick tunnel.
# Settings: Accelerator = GPU T4 x2 (or P100), Internet = ON, Add-ons > Secrets: LLM_API_KEY.
# Paste each "# %%" block into its own cell (or run the file as one cell). Keep the tab open:
# idle sessions disconnect after ~20-60 min; sessions end after 12 h; the URL changes per restart.

# %% 1. secrets + install
import os, re, subprocess, sys, time

try:
    from kaggle_secrets import UserSecretsClient
    os.environ["LLM_API_KEY"] = UserSecretsClient().get_secret("LLM_API_KEY")
except Exception:
    import secrets
    os.environ.setdefault("LLM_API_KEY", secrets.token_hex(16))
MODEL = os.environ.get("MODEL", "qwen3:8b")  # qwen3:4b for more speed

subprocess.run("apt-get -qq install -y zstd >/dev/null", shell=True)  # newer ollama installer needs zstd
subprocess.run("curl -fsSL https://ollama.com/install.sh | sh", shell=True, check=True)
subprocess.run([sys.executable, "-m", "pip", "-q", "install", "fastapi", "uvicorn", "httpx"], check=True)

# %% 2. ollama serve + pull + warm-up
env = {**os.environ, "OLLAMA_KEEP_ALIVE": "-1", "OLLAMA_NUM_PARALLEL": "2", "OLLAMA_HOST": "127.0.0.1:11434"}
subprocess.Popen(["ollama", "serve"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(8)
subprocess.run(["ollama", "pull", MODEL], check=True)
subprocess.run(["curl", "-s", "http://127.0.0.1:11434/api/chat", "-d",
                '{"model":"%s","think":false,"stream":false,"messages":[{"role":"user","content":"hi"}]}' % MODEL],
               stdout=subprocess.DEVNULL)

# %% 3. proxy (same code as llm_server/proxy.py; fetch it or paste it here)
PROXY_URL = os.environ.get("PROXY_URL", "")  # e.g. raw gist URL of llm_server/proxy.py
if PROXY_URL:
    subprocess.run(["curl", "-fsSL", PROXY_URL, "-o", "proxy.py"], check=True)
assert os.path.exists("proxy.py"), "write llm_server/proxy.py into the working dir (%%writefile proxy.py)"
subprocess.Popen([sys.executable, "-m", "uvicorn", "proxy:app", "--host", "127.0.0.1", "--port", "8080"],
                 env=os.environ.copy())
time.sleep(3)

# %% 4. cloudflared quick tunnel -> print BASE URL
subprocess.run("curl -fsSL https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 "
               "-o cloudflared && chmod +x cloudflared", shell=True, check=True)
p = subprocess.Popen(["./cloudflared", "tunnel", "--no-autoupdate", "--url", "http://127.0.0.1:8080"],
                     stderr=subprocess.PIPE, text=True)
for line in p.stderr:
    m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
    if m:
        print("LLM_BASE_URL:", m.group(0) + "/v1")
        print("LLM_MODEL:", MODEL, "| key is your LLM_API_KEY secret")
        break

# %% 5. keep the cell alive (and the tunnel up)
while True:
    time.sleep(60)
