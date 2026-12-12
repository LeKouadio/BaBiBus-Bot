import os
import requests
import hmac
import hashlib
from fastapi import FastAPI, Request, Response, BackgroundTasks
from fastapi.responses import PlainTextResponse
from dotenv import load_dotenv

load_dotenv()

app = FastAPI()

VERIFY_TOKEN = os.getenv("META_VERIFY_TOKEN")
ACCESS_TOKEN = os.getenv("META_ACCESS_TOKEN")
PHONE_NUMBER_ID = os.getenv("META_PHONE_NUMBER_ID")
APP_SECRET = os.getenv("META_APP_SECRET")

# Mémoire temporaire pour éviter les doublons
MESSAGES_TRAITES = set()

@app.get("/")
def read_root():
    return {"message": "Le serveur BaBiBus est en ligne !"}

@app.get("/webhook")
def verify_webhook(request: Request):
    mode = request.query_params.get("hub.mode")
    token = request.query_params.get("hub.verify_token")
    challenge = request.query_params.get("hub.challenge")

    if mode == "subscribe" and token == VERIFY_TOKEN:
        return PlainTextResponse(content=challenge, status_code=200)
    return Response(status_code=403)

@app.post("/webhook")
async def receive_message(request: Request, background_tasks: BackgroundTasks):
    raw_body = await request.body()
    
    # Vérification de la signature Meta (Sécurité)
    signature = request.headers.get("X-Hub-Signature-256")
    if signature and APP_SECRET:
        expected_hash = hmac.new(
            APP_SECRET.encode('utf-8'), 
            raw_body, 
            hashlib.sha256
        ).hexdigest()
        expected_signature = f"sha256={expected_hash}"
        
        if not hmac.compare_digest(expected_signature, signature):
            print("🚨 ALERTE : Signature invalide ! Message rejeté.")
            return Response(status_code=403)

    body = await request.json()
    background_tasks.add_task(process_whatsapp_message, body)
    return {"status": "ok"}

def process_whatsapp_message(body: dict):
    try:
        entry = body.get("entry", [])[0]
        changes = entry.get("changes", [])[0]
        value = changes.get("value", {})
        
        if "messages" in value:
            message = value["messages"][0]
            message_id = message.get("id")
            
            # Déduplication (Éviter de répondre 2 fois au même message)
            if message_id in MESSAGES_TRAITES:
                print(f"⏭️ Message déjà traité, on ignore.")
                return
            MESSAGES_TRAITES.add(message_id)
            
            from_number = message["from"]
            
            if message["type"] == "text":
                text_body = message["text"]["body"]
                print(f"Message reçu de {from_number}: {text_body}")
                send_whatsapp_message(from_number, f"Pong ! J'ai bien reçu : {text_body}")
    except Exception as e:
        print(f"Erreur: {e}")

def send_whatsapp_message(to: str, text: str):
    url = f"https://graph.facebook.com/v21.0/{PHONE_NUMBER_ID}/messages"
    headers = {"Authorization": f"Bearer {ACCESS_TOKEN}", "Content-Type": "application/json"}
    payload = {"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": text}}
    requests.post(url, headers=headers, json=payload)

def send_buttons(to: str, body: str, buttons: list[dict]):
    url = f"https://graph.facebook.com/v21.0/{PHONE_NUMBER_ID}/messages"
    headers = {"Authorization": f"Bearer {ACCESS_TOKEN}", "Content-Type": "application/json"}
    payload = {
        "messaging_product": "whatsapp", "to": to, "type": "interactive",
        "interactive": {
            "type": "button", "body": {"text": body},
            "action": {"buttons": [{"type": "reply", "reply": {"id": b["id"], "title": b["title"]}} for b in buttons]}
        }
    }
    requests.post(url, headers=headers, json=payload)

def send_location_request(to: str, body: str):
    url = f"https://graph.facebook.com/v21.0/{PHONE_NUMBER_ID}/messages"
    headers = {"Authorization": f"Bearer {ACCESS_TOKEN}", "Content-Type": "application/json"}
    payload = {
        "messaging_product": "whatsapp", "to": to, "type": "interactive",
        "interactive": {"type": "location_request_message", "body": {"text": body}, "action": {"name": "send_location"}}
    }
    requests.post(url, headers=headers, json=payload)