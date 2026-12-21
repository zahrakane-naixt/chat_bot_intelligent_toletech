"""
Crée une base MongoDB LOCALE avec les mêmes collections que Toletech et des
données de test, pour développer le chatbot sans toucher à Atlas.

    .venv/bin/python scripts/seed_local_db.py            # base "toletech_local"
    .venv/bin/python scripts/seed_local_db.py --db autre # autre nom de base

Collections (déduites du code des services) : users, storages, reservations,
billings, wallets, transactions, commissionconfigs, paymentproviderconfigs,
paymentintents, producttypes. `chat_sessions` est créée par l'application.

Garde-fou : le script VIDE les collections avant de les remplir, il refuse donc
de tourner sur autre chose qu'un MongoDB local.
"""
import argparse
import os
import sys
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from bson import ObjectId
from pymongo import MongoClient

LOCAL_URL = os.getenv("LOCAL_MONGO_URL", "mongodb://localhost:27017")
COLLECTIONS = [
    "users", "storages", "reservations", "billings", "wallets", "transactions",
    "commissionconfigs", "paymentproviderconfigs", "paymentintents", "producttypes",
]

# Ids fixes : les mêmes à chaque exécution, pratique pour les tests/JWT.
def oid(n: int) -> ObjectId:
    return ObjectId(f"{n:024x}")


ADMIN, PROPRIO_1, PROPRIO_2, AGENT, FARMER_1, FARMER_2, TRANSPORTER = (
    oid(1), oid(2), oid(3), oid(4), oid(5), oid(6), oid(7),
)

NOW = datetime.now(timezone.utc).replace(tzinfo=None)  # Mongo stocke en UTC naïf


def days(n: float) -> datetime:
    return NOW + timedelta(days=n)


def build() -> dict[str, list[dict]]:
    users = [
        {"_id": ADMIN, "name": "Awa Admin", "email": "admin@toletech.test", "roles": ["ADMIN"],
         "isActive": True, "createdAt": days(-200)},
        {"_id": PROPRIO_1, "name": "Moussa Diop", "email": "moussa@toletech.test",
         "roles": ["PROPRIETAIRE"], "isActive": True, "createdAt": days(-180)},
        {"_id": PROPRIO_2, "name": "Fatou Ndiaye", "email": "fatou@toletech.test",
         "roles": ["PROPRIETAIRE"], "isActive": True, "createdAt": days(-150)},
        {"_id": AGENT, "name": "Ibrahima Sow", "email": "agent@toletech.test", "roles": ["AGENT"],
         "assignedRegion": "Kaolack", "isActive": True, "createdAt": days(-120)},
        {"_id": FARMER_1, "name": "Cheikh Fall", "email": "cheikh@toletech.test",
         "roles": ["AGRICULTEUR"], "isActive": True, "createdAt": days(-100)},
        {"_id": FARMER_2, "name": "Aminata Ba", "email": "aminata@toletech.test",
         "roles": ["AGRICULTEUR"], "isActive": True, "createdAt": days(-90)},
        {"_id": TRANSPORTER, "name": "Ousmane Camara", "email": "ousmane@toletech.test",
         "phone": "+221770000001", "roles": ["TRANSPORTEUR"], "isActive": True,
         "isAvailableForTransport": True, "location": "Kaolack",
         "serviceZones": ["Kaolack", "Fatick", "Dakar"], "createdAt": days(-80)},
    ]

    s1, s2, s3, s4 = oid(101), oid(102), oid(103), oid(104)
    storages = [
        {"_id": s1, "owner": PROPRIO_1, "name": "Froid Kaolack Centre", "storageType": "COLD_ROOM",
         "address": {"city": "Kaolack", "region": "Kaolack"}, "location": "Kaolack, Médina",
         "capacity": 5000, "reservedCapacity": 3200, "capacityUnit": "kg", "costPerKgPerDay": 15,
         "isAvailable": True, "acceptedProducts": ["Mangue", "Oignon", "Tomate"], "createdAt": days(-170)},
        {"_id": s2, "owner": PROPRIO_1, "name": "Froid Fatick Nord", "storageType": "COLD_ROOM",
         "address": {"city": "Fatick", "region": "Fatick"}, "location": "Fatick, Zone industrielle",
         "capacity": 3000, "reservedCapacity": 3000, "capacityUnit": "kg", "costPerKgPerDay": 12,
         "isAvailable": True, "acceptedProducts": ["Maïs", "Oignon"], "createdAt": days(-160)},
        {"_id": s3, "owner": PROPRIO_2, "name": "Chambre Froide Dakar Port", "storageType": "FREEZER",
         "address": {"city": "Dakar", "region": "Dakar"}, "location": "Dakar, Port",
         "capacity": 10000, "reservedCapacity": 2500, "capacityUnit": "kg", "costPerKgPerDay": 25,
         "isAvailable": True, "acceptedProducts": ["Poisson", "Mangue"], "createdAt": days(-140)},
        {"_id": s4, "owner": PROPRIO_2, "name": "Froid Kaolack Sud", "storageType": "COLD_ROOM",
         "address": {"city": "Kaolack", "region": "Kaolack"}, "location": "Kaolack, Sud",
         "capacity": 2000, "reservedCapacity": 400, "capacityUnit": "kg", "costPerKgPerDay": 14,
         "isAvailable": False, "acceptedProducts": ["Tomate", "Maïs"], "createdAt": days(-130)},
    ]

    no_dispute = {"status": "NONE"}
    reservations = [
        {"_id": oid(201), "storage": s1, "user": FARMER_1, "status": "CONFIRMÉ", "quantity": 1200,
         "quantityUnit": "kg", "reservedFrom": days(-10), "reservedTo": days(3), "dispute": no_dispute,
         "notes": "Stockage de mangues", "needsTransport": True, "transportStatus": "PENDING",
         "createdAt": days(-12)},
        {"_id": oid(202), "storage": s1, "user": FARMER_2, "status": "EN_ATTENTE", "quantity": 800,
         "quantityUnit": "kg", "reservedFrom": days(2), "reservedTo": days(12), "dispute": no_dispute,
         "notes": "Oignons", "needsTransport": False, "createdAt": days(-1)},
        {"_id": oid(203), "storage": s2, "user": FARMER_1, "status": "APPROUVÉ", "quantity": 3000,
         "quantityUnit": "kg", "reservedFrom": days(-5), "reservedTo": days(5), "dispute": no_dispute,
         "notes": "Maïs de saison", "needsTransport": False, "createdAt": days(-7)},
        {"_id": oid(204), "storage": s3, "user": FARMER_2, "status": "CONFIRMÉ", "quantity": 2500,
         "quantityUnit": "kg", "reservedFrom": days(-20), "reservedTo": days(20), "dispute": no_dispute,
         "notes": "Poisson frais, mangue", "needsTransport": True, "transportStatus": "ASSIGNED",
         "createdAt": days(-25)},
        {"_id": oid(205), "storage": s3, "user": FARMER_1, "status": "TERMINÉ", "quantity": 600,
         "quantityUnit": "kg", "reservedFrom": days(-60), "reservedTo": days(-40),
         "dispute": {"status": "OPEN", "reason": "Température non respectée"},
         "notes": "Mangue", "createdAt": days(-65)},
        {"_id": oid(206), "storage": s4, "user": FARMER_2, "status": "EN_ATTENTE", "quantity": 400,
         "quantityUnit": "kg", "reservedFrom": days(1), "reservedTo": days(8), "dispute": no_dispute,
         "notes": "Tomate", "needsTransport": False, "createdAt": days(-2)},
        {"_id": oid(207), "storage": s1, "user": FARMER_1, "status": "TERMINÉ", "quantity": 500,
         "quantityUnit": "kg", "reservedFrom": days(-90), "reservedTo": days(-70), "dispute": no_dispute,
         "notes": "Tomate", "createdAt": days(-95)},
    ]

    billings = [
        {"_id": oid(301), "reservation": oid(207), "storage": s1, "user": FARMER_1,
         "totalAmount": 150000, "currency": "XOF", "days": 20, "status": "PAID", "createdAt": days(-70)},
        {"_id": oid(302), "reservation": oid(205), "storage": s3, "user": FARMER_1,
         "totalAmount": 300000, "currency": "XOF", "days": 20, "status": "PAID", "createdAt": days(-40)},
        {"_id": oid(303), "reservation": oid(204), "storage": s3, "user": FARMER_2,
         "totalAmount": 2500000, "currency": "XOF", "days": 40, "status": "PAID", "createdAt": days(-24)},
        {"_id": oid(304), "reservation": oid(201), "storage": s1, "user": FARMER_1,
         "totalAmount": 234000, "currency": "XOF", "days": 13, "status": "PENDING", "createdAt": days(-11)},
        {"_id": oid(305), "reservation": oid(203), "storage": s2, "user": FARMER_1,
         "totalAmount": 360000, "currency": "XOF", "days": 10, "status": "PENDING", "createdAt": days(-6)},
    ]

    w1, w2 = oid(401), oid(402)
    wallets = [
        {"_id": w1, "user": PROPRIO_1, "balance": 120000, "currency": "XOF", "totalEarned": 450000,
         "totalPaidOut": 330000, "lastPayoutAt": days(-15)},
        {"_id": w2, "user": PROPRIO_2, "balance": 800000, "currency": "XOF", "totalEarned": 2800000,
         "totalPaidOut": 2000000, "lastPayoutAt": days(-5)},
    ]

    def tx(n, wallet, typ, amount, desc, ago, status="COMPLETED"):
        return {"_id": oid(500 + n), "wallet": wallet, "type": typ, "amount": amount,
                "description": desc, "status": status, "createdAt": days(-ago),
                "processedAt": days(-ago)}

    transactions = [
        tx(1, w1, "ESCROW_RELEASE", 150000, "Paiement réservation Froid Kaolack Centre", 70),
        tx(2, w1, "COMMISSION", -15000, "Commission plateforme 10%", 70),
        tx(3, w1, "PAYOUT", -330000, "Virement Wave", 15),
        tx(4, w2, "ESCROW_RELEASE", 300000, "Paiement réservation Dakar Port", 40),
        tx(5, w2, "COMMISSION", -30000, "Commission plateforme 10%", 40),
        tx(6, w2, "ESCROW_RELEASE", 2500000, "Paiement réservation Dakar Port", 24),
        tx(7, w2, "COMMISSION", -250000, "Commission plateforme 10%", 24),
        tx(8, w2, "PAYOUT", -2000000, "Virement Orange Money", 5),
        tx(9, w1, "COMMISSION", -2000, "Commission plateforme (ce mois)", 1),
    ]

    commissionconfigs = [
        {"transactionType": "STORAGE", "mode": "PERCENTAGE", "value": 10, "currency": "XOF", "isActive": True},
        {"transactionType": "TRANSPORT", "mode": "PERCENTAGE", "value": 8, "currency": "XOF", "isActive": True},
    ]
    paymentproviderconfigs = [
        {"provider": "WAVE", "label": "Wave", "isEnabled": True},
        {"provider": "ORANGE_MONEY", "label": "Orange Money", "isEnabled": True},
        {"provider": "CARD", "label": "Carte bancaire", "isEnabled": False},
    ]
    paymentintents = [
        {"status": "SUCCEEDED", "amount": 150000, "provider": "WAVE", "createdAt": days(-70)},
        {"status": "SUCCEEDED", "amount": 300000, "provider": "ORANGE_MONEY", "createdAt": days(-40)},
        {"status": "TIMEOUT", "amount": 234000, "provider": "WAVE", "createdAt": days(-10)},
        {"status": "FAILED", "amount": 360000, "provider": "ORANGE_MONEY", "createdAt": days(-5)},
    ]
    producttypes = [{"name": n, "isActive": True} for n in
                    ["Mangue", "Oignon", "Tomate", "Maïs", "Poisson"]]

    return {
        "users": users, "storages": storages, "reservations": reservations,
        "billings": billings, "wallets": wallets, "transactions": transactions,
        "commissionconfigs": commissionconfigs,
        "paymentproviderconfigs": paymentproviderconfigs,
        "paymentintents": paymentintents, "producttypes": producttypes,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="toletech_local")
    args = ap.parse_args()

    host = urlparse(LOCAL_URL).hostname
    if host not in ("localhost", "127.0.0.1", "::1"):
        print(f"Refus : {LOCAL_URL} n'est pas un MongoDB local.", file=sys.stderr)
        return 1

    db = MongoClient(LOCAL_URL, serverSelectionTimeoutMS=3000)[args.db]
    for name, docs in build().items():
        db[name].drop()
        db[name].insert_many(docs)
        print(f"{name:24} {len(docs)} documents")

    db.users.create_index("roles")
    db.storages.create_index("owner")
    db.storages.create_index("address.region")
    db.reservations.create_index("storage")
    db.reservations.create_index("user")
    db.billings.create_index("storage")
    db.wallets.create_index("user", unique=True)
    db.transactions.create_index([("wallet", 1), ("createdAt", -1)])

    print(f"\nBase '{args.db}' prête sur {LOCAL_URL}")
    print("Dans .env :  MONGO_URL=" + LOCAL_URL + f"   DB_NAME={args.db}\n")
    print("Utilisateurs de test (claim `id` du JWT) :")
    for label, uid in [("ADMIN", ADMIN), ("PROPRIETAIRE (Moussa)", PROPRIO_1),
                       ("PROPRIETAIRE (Fatou)", PROPRIO_2), ("AGENT (Kaolack)", AGENT),
                       ("AGRICULTEUR (Cheikh)", FARMER_1), ("AGRICULTEUR (Aminata)", FARMER_2)]:
        print(f"  {label:24} {uid}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
