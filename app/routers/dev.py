"""
Outils de DÉVELOPPEMENT : générer un JWT depuis Swagger.

En production, les tokens sont émis par le backend Toletech (le chatbot ne fait
que les vérifier avec le secret partagé). Ce routeur fabrique des tokens avec ce
même secret : il n'est donc monté que si ENABLE_DEV_TOKEN=true, et ne doit
JAMAIS l'être en production.
"""
import time
from typing import Optional

import jwt
from bson import ObjectId
from bson.errors import InvalidId
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from pymongo.database import Database

from app.config import settings
from app.database import get_db

router = APIRouter(prefix="/dev", tags=["dev (jamais en production)"])
# Page de test vocale : montée si ENABLE_DEV_TOKEN (voir main.py).
ui_router = APIRouter(prefix="/dev", include_in_schema=False)


class DevTokenRequest(BaseModel):
    email: Optional[str] = Field(default=None, examples=["moussa@toletech.test"])
    user_id: Optional[str] = None  # alternative à l'email


@router.get("/users")
def list_users(db: Database = Depends(get_db)):
    """Comptes de la base, pour savoir quel email utiliser."""
    return [
        {
            "user_id": str(u["_id"]),
            "name": u.get("name"),
            "email": u.get("email"),
            "roles": u.get("roles", []),
        }
        for u in db.users.find({}, {"name": 1, "email": 1, "roles": 1}).limit(50)
    ]


@router.post("/token")
def create_token(body: DevTokenRequest, db: Database = Depends(get_db)):
    """Retourne un JWT pour un utilisateur existant (par email ou user_id)."""
    if body.email:
        user = db.users.find_one({"email": body.email})
    elif body.user_id:
        try:
            user = db.users.find_one({"_id": ObjectId(body.user_id)})
        except InvalidId:
            user = None
    else:
        raise HTTPException(status_code=422, detail="Fournir 'email' ou 'user_id'.")
    if user is None:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")

    ttl = settings.dev_token_ttl_minutes * 60
    token = jwt.encode(
        {"id": str(user["_id"]), "exp": int(time.time()) + ttl},
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": ttl,
        "user_id": str(user["_id"]),
        "roles": user.get("roles", []),
    }


_VOICE_PAGE = """<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><title>Toletech - test chat</title>
<style>
 body{font:15px system-ui;max-width:760px;margin:2rem auto;padding:0 1rem;color:#222}
 fieldset{margin:1rem 0;border:1px solid #ccc;border-radius:8px} legend{font-weight:600}
 input[type=text]{width:100%;box-sizing:border-box;padding:.4rem} button{padding:.5rem 1rem;margin:.3rem .3rem .3rem 0}
 #rec.on{background:#d33;color:#fff} pre{background:#f4f4f4;padding:.6rem;border-radius:6px;white-space:pre-wrap}
 audio{width:100%;margin-top:.5rem} small{color:#666}
</style></head><body>
<h2>Test du chatbot (dev)</h2>
<fieldset><legend>Identité</legend>
 <input id="tok" type="text" placeholder="Token JWT (obtenu avec POST /dev/token)">
 <small>Session : <span id="sid">(nouvelle)</span> <a href="#" onclick="setSid('');return false">nouvelle conversation</a></small>
</fieldset>
<fieldset><legend>Langue (parlée et de la réponse)</legend>
 <select id="lang"><option value="fr">Français</option><option value="en">English</option><option value="wo">Wolof</option></select>
</fieldset>
<fieldset><legend>Message vocal</legend>
 <button id="rec">Enregistrer</button> <input id="file" type="file" accept="audio/*">
 <button id="send">Envoyer le fichier</button> <small id="st"></small>
</fieldset>
<fieldset><legend>Message texte</legend>
 <input id="txt" type="text" placeholder="Votre question" onkeydown="if(event.key==='Enter')sendText()">
 <button onclick="sendText()">Envoyer</button>
</fieldset>
<h3>Résultat</h3>
<p><b>Vous avez dit :</b> <span id="said">-</span></p>
<p><b>Réponse :</b> <span id="ans">-</span></p>
<audio id="player" controls></audio>
<a id="dl" href="#" download="reponse.wav" style="display:none">Télécharger l'audio</a>
<p><b>Outils appelés :</b></p><pre id="tools">-</pre>
<script>
let sid='', rec=null, chunks=[];
const $=id=>document.getElementById(id);
function setSid(v){sid=v;$('sid').textContent=v||'(nouvelle)'}
function headers(extra){const h={...extra};
 if($('tok').value.trim())h['Authorization']='Bearer '+$('tok').value.trim();
 return h}
function show(d){ $('ans').textContent=d.response||JSON.stringify(d);
 $('said').textContent=d.transcript||'(texte saisi)'; $('tools').textContent=JSON.stringify(d.tools_used||[],null,1);
 if(d.session_id)setSid(d.session_id);
 if(d.audio_base64){const u='data:'+(d.audio_mime||'audio/wav')+';base64,'+d.audio_base64;$('player').src=u;$('player').play().catch(()=>{});$('dl').href=u;$('dl').style.display='inline'}
 else{$('player').removeAttribute('src');$('dl').style.display='none'}}
async function call(url,opts){$('st').textContent='envoi...';
 try{const r=await fetch(url,opts);const d=await r.json();
  if(!r.ok){$('ans').textContent='Erreur '+r.status+' : '+(d.detail||JSON.stringify(d));$('said').textContent='-';return}
  show(d)}catch(e){$('ans').textContent='Erreur réseau : '+e}finally{$('st').textContent=''}}
function sendAudio(blob,name){const f=new FormData();f.append('file',blob,name);if(sid)f.append('session_id',sid);f.append('language',$('lang').value);
 call('/chat/voice',{method:'POST',headers:headers(),body:f})}
$('send').onclick=()=>{const f=$('file').files[0];if(!f){alert('Choisissez un fichier audio');return}sendAudio(f,f.name)};
function sendText(){const m=$('txt').value.trim();if(!m)return;
 call('/chat',{method:'POST',headers:headers({'Content-Type':'application/json'}),body:JSON.stringify({message:m,session_id:sid||null,language:$('lang').value})});$('txt').value=''}
$('rec').onclick=async()=>{
 if(rec){rec.stop();return}
 const stream=await navigator.mediaDevices.getUserMedia({audio:true});
 rec=new MediaRecorder(stream);chunks=[];
 rec.ondataavailable=e=>chunks.push(e.data);
 rec.onstop=()=>{stream.getTracks().forEach(t=>t.stop());$('rec').textContent='Enregistrer';$('rec').classList.remove('on');
  const b=new Blob(chunks,{type:rec.mimeType});rec=null;sendAudio(b,'micro')};
 rec.start();$('rec').textContent='Arrêter et envoyer';$('rec').classList.add('on')};
</script></body></html>"""


@ui_router.get("/voice", response_class=HTMLResponse)
def voice_test_page():
    """Page de test : enregistrer ou choisir un audio, voir la transcription et écouter la réponse."""
    return _VOICE_PAGE
