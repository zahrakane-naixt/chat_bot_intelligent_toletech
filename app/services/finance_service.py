from datetime import datetime, timedelta
from typing import Any, Optional

from bson import ObjectId
from pymongo.database import Database


def _get_wallet(db: Database, owner_id: str) -> Optional[dict]:
    return db.wallets.find_one({"user": ObjectId(owner_id)})


def get_wallet_summary(db: Database, owner_id: str) -> dict[str, Any]:
    """Solde actuel, total gagné, total déjà payé, et dernier virement du propriétaire."""
    wallet = _get_wallet(db, owner_id)
    if wallet is None:
        return {
            "balance": 0,
            "currency": "XOF",
            "totalEarned": 0,
            "totalPaidOut": 0,
            "lastPayoutAt": None,
            "hasWallet": False,
        }

    return {
        "balance": wallet.get("balance", 0),
        "currency": wallet.get("currency", "XOF"),
        "totalEarned": wallet.get("totalEarned", 0),
        "totalPaidOut": wallet.get("totalPaidOut", 0),
        "lastPayoutAt": wallet.get("lastPayoutAt"),
        "hasWallet": True,
    }


def list_recent_transactions(
    db: Database, owner_id: str, transaction_type: Optional[str] = None, limit: int = 20
) -> list[dict[str, Any]]:
    """
    Historique des transactions du propriétaire (COMMISSION, PAYOUT,
    ESCROW_RELEASE...), triées de la plus récente à la plus ancienne.
    """
    wallet = _get_wallet(db, owner_id)
    if wallet is None:
        return []

    query: dict[str, Any] = {"wallet": wallet["_id"]}
    if transaction_type:
        query["type"] = transaction_type

    cursor = (
        db.transactions.find(
            query,
            {
                "type": 1,
                "amount": 1,
                "description": 1,
                "status": 1,
                "processedAt": 1,
                "createdAt": 1,
            },
        )
        .sort("createdAt", -1)
        .limit(limit)
    )

    results = []
    for doc in cursor:
        doc["_id"] = str(doc["_id"])
        results.append(doc)
    return results


def get_pending_billings(db: Database, owner_id: str) -> list[dict[str, Any]]:
    """
    Factures en attente de paiement (status=PENDING) concernant les
    chambres froides du propriétaire.
    """
    pipeline = [
        {
            "$lookup": {
                "from": "storages",
                "localField": "storage",
                "foreignField": "_id",
                "as": "storageInfo",
            }
        },
        {"$unwind": "$storageInfo"},
        {
            "$match": {
                "storageInfo.owner": ObjectId(owner_id),
                "status": "PENDING",
            }
        },
        {
            "$project": {
                "_id": 0,
                "billingId": {"$toString": "$_id"},
                "storageName": "$storageInfo.name",
                "totalAmount": 1,
                "currency": 1,
                "days": 1,
                "createdAt": 1,
            }
        },
        {"$sort": {"createdAt": -1}},
    ]
    return list(db.billings.aggregate(pipeline))


def get_commission_paid(
    db: Database, owner_id: str, days: Optional[int] = None
) -> dict[str, Any]:
    """
    Total des commissions prélevées par la plateforme sur le wallet du
    propriétaire. Si `days` est fourni, ne considère que les N derniers jours.
    """
    wallet = _get_wallet(db, owner_id)
    if wallet is None:
        return {"totalCommission": 0, "currency": "XOF", "count": 0}

    query: dict[str, Any] = {"wallet": wallet["_id"], "type": "COMMISSION"}
    if days is not None:
        since = datetime.utcnow() - timedelta(days=days)
        query["createdAt"] = {"$gte": since}

    pipeline = [
        {"$match": query},
        {
            "$group": {
                "_id": None,
                "totalCommission": {"$sum": "$amount"},
                "count": {"$sum": 1},
            }
        },
    ]
    result = list(db.transactions.aggregate(pipeline))
    if not result:
        return {"totalCommission": 0, "currency": "XOF", "count": 0}

    row = result[0]
    return {
        "totalCommission": row.get("totalCommission", 0),
        "currency": "XOF",
        "count": row.get("count", 0),
    }