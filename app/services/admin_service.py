from datetime import datetime
from typing import Any, Optional

from pymongo.database import Database


def count_active_users_by_role(db: Database, admin_id: str = None) -> list[dict[str, Any]]:
    """Nombre d'utilisateurs actifs, regroupés par rôle."""
    pipeline = [
        {"$match": {"isActive": True}},
        {"$unwind": "$roles"},
        {"$group": {"_id": "$roles", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}},
    ]
    results = db.users.aggregate(pipeline)
    return [{"role": r["_id"], "count": r["count"]} for r in results]


def get_transaction_volume_this_month(db: Database, admin_id: str = None) -> dict[str, Any]:
    """Volume total des transactions du mois calendaire en cours, par type."""
    now = datetime.utcnow()
    start = datetime(now.year, now.month, 1)
    next_month = (
        datetime(now.year + 1, 1, 1)
        if now.month == 12
        else datetime(now.year, now.month + 1, 1)
    )

    pipeline = [
        {"$match": {"createdAt": {"$gte": start, "$lt": next_month}}},
        {
            "$group": {
                "_id": "$type",
                "totalAmount": {"$sum": "$amount"},
                "count": {"$sum": 1},
            }
        },
        {"$sort": {"totalAmount": -1}},
    ]
    by_type = [
        {"type": r["_id"], "totalAmount": r["totalAmount"], "count": r["count"]}
        for r in db.transactions.aggregate(pipeline)
    ]
    return {
        "periodStart": start,
        "periodEnd": next_month,
        "byType": by_type,
        "totalAmount": sum(r["totalAmount"] for r in by_type),
        "totalCount": sum(r["count"] for r in by_type),
        "currency": "XOF",
    }


def get_commission_summary(db: Database, admin_id: str = None) -> dict[str, Any]:
    """
    Total des commissions effectivement prélevées (transactions type
    COMMISSION), plus les taux configurés par type (STORAGE / TRANSPORT).
    """
    pipeline = [
        {"$match": {"type": "COMMISSION"}},
        {
            "$group": {
                "_id": None,
                "totalCommission": {"$sum": "$amount"},
                "count": {"$sum": 1},
            }
        },
    ]
    result = list(db.transactions.aggregate(pipeline))
    total = result[0] if result else {"totalCommission": 0, "count": 0}

    configured_rates = list(
        db.commissionconfigs.find(
            {"isActive": True},
            {"_id": 0, "transactionType": 1, "mode": 1, "value": 1, "currency": 1},
        )
    )

    return {
        "totalCommissionCollected": total.get("totalCommission", 0),
        "currency": "XOF",
        "transactionCount": total.get("count", 0),
        "configuredRates": configured_rates,
        "note": (
            "Le détail STORAGE vs TRANSPORT n'est pas disponible séparément "
            "dans les transactions actuelles ; seuls les taux configurés "
            "sont distingués par type."
        ),
    }


def get_enabled_payment_providers(db: Database, admin_id: str = None) -> list[dict[str, Any]]:
    """Liste des moyens de paiement actuellement activés sur la plateforme."""
    cursor = db.paymentproviderconfigs.find(
        {"isEnabled": True}, {"_id": 0, "provider": 1, "label": 1}
    )
    return list(cursor)


def count_payment_intents_by_status(
    db: Database, admin_id: str = None, status: str = "TIMEOUT"
) -> dict[str, Any]:
    """Nombre de tentatives de paiement ayant un statut donné (TIMEOUT par défaut)."""
    count = db.paymentintents.count_documents({"status": status})
    return {"status": status, "count": count}


def get_most_reserved_products(db: Database, admin_id: str = None, limit: int = 10) -> list[dict[str, Any]]:
    """
    Produits les plus mentionnés dans les réservations (recherche du nom du
    produit dans le champ notes des réservations, faute de champ structuré).
    """
    product_names = [p["name"] for p in db.producttypes.find({"isActive": True}, {"name": 1})]

    counts = []
    for name in product_names:
        count = db.reservations.count_documents(
            {"notes": {"$regex": name, "$options": "i"}}
        )
        if count > 0:
            counts.append({"product": name, "reservationCount": count})

    counts.sort(key=lambda x: x["reservationCount"], reverse=True)
    return counts[:limit]


def get_storage_count_by_region(db: Database, admin_id: str = None) -> list[dict[str, Any]]:
    """Nombre de chambres froides par région, triées de la plus fournie à la moins fournie."""
    pipeline = [
        {"$group": {"_id": "$address.region", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}},
    ]
    return [{"region": r["_id"], "count": r["count"]} for r in db.storages.aggregate(pipeline)]


def get_reservation_count_by_region(db: Database, admin_id: str = None) -> list[dict[str, Any]]:
    """Nombre de réservations par région (via l'entrepôt réservé)."""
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
        {"$group": {"_id": "$storageInfo.address.region", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}},
    ]
    return [
        {"region": r["_id"], "count": r["count"]}
        for r in db.reservations.aggregate(pipeline)
    ]


def get_average_occupancy_rate(db: Database, admin_id: str = None) -> dict[str, Any]:
    """
    Taux d'occupation moyen sur toutes les chambres froides de la plateforme.
    Fournit à la fois la moyenne simple des taux par entrepôt et le taux
    global pondéré (somme réservée / somme capacité).
    """
    storages = list(db.storages.find({}, {"capacity": 1, "reservedCapacity": 1}))
    if not storages:
        return {"averageOccupancyRate": 0, "globalOccupancyRate": 0, "storageCount": 0}

    rates = []
    total_capacity = 0
    total_reserved = 0
    for s in storages:
        capacity = s.get("capacity", 0) or 0
        reserved = s.get("reservedCapacity", 0) or 0
        total_capacity += capacity
        total_reserved += reserved
        if capacity > 0:
            rates.append(reserved / capacity * 100)

    avg_rate = round(sum(rates) / len(rates), 1) if rates else 0
    global_rate = round((total_reserved / total_capacity) * 100, 1) if total_capacity > 0 else 0

    return {
        "averageOccupancyRate": avg_rate,
        "globalOccupancyRate": global_rate,
        "storageCount": len(storages),
    }


def get_average_reservation_duration(db: Database, admin_id: str = None) -> dict[str, Any]:
    """Durée moyenne (en jours) des réservations ayant des dates de début/fin."""
    pipeline = [
        {"$match": {"reservedFrom": {"$exists": True}, "reservedTo": {"$exists": True}}},
        {
            "$project": {
                "durationDays": {
                    "$divide": [
                        {"$subtract": ["$reservedTo", "$reservedFrom"]},
                        1000 * 60 * 60 * 24,
                    ]
                }
            }
        },
        {"$group": {"_id": None, "avgDuration": {"$avg": "$durationDays"}, "count": {"$sum": 1}}},
    ]
    result = list(db.reservations.aggregate(pipeline))
    if not result:
        return {"averageDurationDays": 0, "count": 0}

    row = result[0]
    return {"averageDurationDays": round(row.get("avgDuration", 0), 1), "count": row.get("count", 0)}


def get_average_billing_amount(db: Database, admin_id: str = None, status: Optional[str] = None) -> dict[str, Any]:
    """Montant moyen des factures, avec option de filtrer par statut (ex: PAID)."""
    query: dict[str, Any] = {}
    if status:
        query["status"] = status

    pipeline = [
        {"$match": query},
        {"$group": {"_id": None, "avgAmount": {"$avg": "$totalAmount"}, "count": {"$sum": 1}}},
    ]
    result = list(db.billings.aggregate(pipeline))
    if not result:
        return {"averageAmount": 0, "currency": "XOF", "count": 0}

    row = result[0]
    return {
        "averageAmount": round(row.get("avgAmount", 0), 2),
        "currency": "XOF",
        "count": row.get("count", 0),
    }


def get_reservations_by_month(db: Database, admin_id: str = None) -> list[dict[str, Any]]:
    """
    Évolution du nombre de réservations créées, groupées par mois
    (format AAAA-MM), triées chronologiquement.
    """
    pipeline = [
        {
            "$group": {
                "_id": {"year": {"$year": "$createdAt"}, "month": {"$month": "$createdAt"}},
                "count": {"$sum": 1},
            }
        },
        {"$sort": {"_id.year": 1, "_id.month": 1}},
    ]
    return [
        {"month": f"{r['_id']['year']:04d}-{r['_id']['month']:02d}", "count": r["count"]}
        for r in db.reservations.aggregate(pipeline)
    ]