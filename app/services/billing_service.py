from typing import Any

from bson import ObjectId
from pymongo.database import Database


def revenue_by_storage(db: Database, owner_id: str) -> list[dict[str, Any]]:
    """
    Retourne le chiffre d'affaires total (factures PAID uniquement) généré
    par chaque chambre froide du propriétaire, du plus rentable au moins
    rentable.
    """
    pipeline = [
        {"$match": {"status": "PAID"}},
        {
            "$lookup": {
                "from": "storages",
                "localField": "storage",
                "foreignField": "_id",
                "as": "storageInfo",
            }
        },
        {"$unwind": "$storageInfo"},
        {"$match": {"storageInfo.owner": ObjectId(owner_id)}},
        {
            "$group": {
                "_id": "$storage",
                "storageName": {"$first": "$storageInfo.name"},
                "totalRevenue": {"$sum": "$totalAmount"},
                "paidInvoicesCount": {"$sum": 1},
            }
        },
        {"$sort": {"totalRevenue": -1}},
    ]

    results = list(db.billings.aggregate(pipeline))
    return [
        {
            "storageId": str(r["_id"]),
            "storageName": r.get("storageName"),
            "totalRevenue": r.get("totalRevenue", 0),
            "currency": "XOF",
            "paidInvoicesCount": r.get("paidInvoicesCount", 0),
        }
        for r in results
    ]