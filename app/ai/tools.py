from app.services import storage_service
from app.services import billing_service
from app.services import reservation_service
from app.services import finance_service
from app.services import agent_service
from app.services import admin_service
from app.services import agriculteur_service

# Schémas des outils (nom, description, input_schema au format JSON Schema).
# Ils sont convertis pour Gemini par `to_gemini_declarations` (en bas du fichier).
# Chaque "name" doit correspondre à une clé dans TOOL_FUNCTIONS ci-dessous.
PROPRIETAIRE_TOOLS = [
    {
        "name": "count_storages",
        "description": (
            "Retourne le nombre de chambres froides / entrepôts appartenant "
            "au propriétaire connecté."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_capacity_summary",
        "description": (
            "Retourne la capacité totale, la capacité réservée et la capacité "
            "disponible, agrégées sur toutes les chambres froides du propriétaire."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_occupancy_rates",
        "description": (
            "Retourne le taux de remplissage (en %) de chaque chambre froide "
            "du propriétaire, une par une."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "list_storages",
        "description": (
            "Retourne la liste détaillée de toutes les chambres froides du "
            "propriétaire : nom, type, localisation, capacité, disponibilité."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_accepted_products",
        "description": (
            "Retourne les produits acceptés par chambre froide. Peut être "
            "filtré par nom (ou partie du nom) d'une chambre froide précise."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "storage_name": {
                    "type": "string",
                    "description": (
                        "Nom ou partie du nom de la chambre froide à filtrer. "
                        "Ne pas fournir pour obtenir toutes les chambres froides."
                    ),
                }
            },
            "required": [],
        },
    },
    {
        "name": "get_available_storages",
        "description": (
            "Retourne les chambres froides du propriétaire qui ont encore de "
            "la capacité disponible actuellement (pas encore pleines)."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_revenue_by_storage",
        "description": (
            "Retourne le chiffre d'affaires total généré par chaque chambre "
            "froide du propriétaire (basé sur les factures payées), triées "
            "de la plus rentable à la moins rentable. Utile pour répondre à "
            "des questions comme 'quel entrepôt me rapporte le plus ?'."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_reservation_status_counts",
        "description": (
            "Retourne le nombre de réservations du propriétaire regroupées "
            "par statut (EN_ATTENTE, APPROUVÉ, CONFIRMÉ, etc.). Utile pour "
            "'combien de réservations en attente ?'."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "list_reservations",
        "description": (
            "Retourne la liste détaillée des réservations du propriétaire "
            "(locataire, entrepôt, dates, quantité, statut), triées des plus "
            "récentes aux plus anciennes. Peut être filtrée par statut."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "description": (
                        "Statut exact à filtrer (ex: EN_ATTENTE, APPROUVÉ, "
                        "CONFIRMÉ). Ne pas fournir pour tout récupérer."
                    ),
                },
                "limit": {
                    "type": "integer",
                    "description": "Nombre maximum de réservations à retourner (défaut : 20).",
                },
            },
            "required": [],
        },
    },
    {
        "name": "get_reservations_ending_soon",
        "description": (
            "Retourne les réservations actives (APPROUVÉ ou CONFIRMÉ) dont la "
            "date de fin arrive dans les prochains jours. Utile pour "
            "anticiper les libérations de capacité prochaines."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "days": {
                    "type": "integer",
                    "description": "Nombre de jours à partir d'aujourd'hui (défaut : 7).",
                }
            },
            "required": [],
        },
    },
    {
        "name": "get_disputed_reservations",
        "description": (
            "Retourne les réservations du propriétaire ayant un litige actif "
            "en cours (dispute différent de NONE)."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_recent_reservations",
        "description": (
            "Retourne les réservations créées dans les N derniers jours. "
            "Utile pour répondre à 'qui a réservé chez moi récemment / cette "
            "semaine ?'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "days": {
                    "type": "integer",
                    "description": "Nombre de jours en arrière à considérer (défaut : 7).",
                }
            },
            "required": [],
        },
    },
    {
        "name": "get_wallet_summary",
        "description": (
            "Retourne le solde actuel du portefeuille du propriétaire, le "
            "total gagné, le total déjà payé (viré), et la date du dernier "
            "virement. Utile pour 'quel est mon solde ?' ou 'combien j'ai "
            "gagné ?'."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "list_recent_transactions",
        "description": (
            "Retourne l'historique des transactions du portefeuille du "
            "propriétaire (commissions prélevées, virements reçus, "
            "déblocages de paiement), triées de la plus récente à la plus "
            "ancienne. Peut être filtré par type."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "transaction_type": {
                    "type": "string",
                    "description": (
                        "Type exact à filtrer : COMMISSION, PAYOUT ou "
                        "ESCROW_RELEASE. Ne pas fournir pour tout récupérer."
                    ),
                },
                "limit": {
                    "type": "integer",
                    "description": "Nombre maximum de transactions à retourner (défaut : 20).",
                },
            },
            "required": [],
        },
    },
    {
        "name": "get_pending_billings",
        "description": (
            "Retourne les factures en attente de paiement (status PENDING) "
            "concernant les chambres froides du propriétaire. Utile pour "
            "'quelles factures sont en attente ?'."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_commission_paid",
        "description": (
            "Retourne le montant total des commissions prélevées par la "
            "plateforme sur le portefeuille du propriétaire, avec le nombre "
            "de prélèvements. Peut être limité aux N derniers jours."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "days": {
                    "type": "integer",
                    "description": (
                        "Ne considérer que les N derniers jours. Ne pas "
                        "fournir pour le total depuis toujours."
                    ),
                }
            },
            "required": [],
        },
    },
]

AGENT_TOOLS = [
    {
        "name": "count_storages_in_region",
        "description": (
            "Retourne le nombre de chambres froides situées dans la région "
            "assignée à l'agent connecté."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "list_storages_in_region",
        "description": (
            "Retourne la liste détaillée des chambres froides situées dans "
            "la région assignée à l'agent (nom, type, capacité, disponibilité)."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_reservation_status_counts_in_region",
        "description": (
            "Retourne le nombre de réservations regroupées par statut, "
            "uniquement pour les chambres froides de la région assignée à "
            "l'agent."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "list_pending_reservations_in_region",
        "description": (
            "Retourne les réservations en attente de validation (EN_ATTENTE) "
            "dans la région de l'agent. Utile pour 'quelles réservations "
            "dois-je valider ?'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "description": "Nombre maximum de réservations à retourner (défaut : 20).",
                }
            },
            "required": [],
        },
    },
    {
        "name": "list_disputed_reservations_in_region",
        "description": (
            "Retourne les réservations ayant un litige actif dans la région "
            "de l'agent. Utile pour 'y a-t-il des litiges à traiter ?'."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
]

ADMIN_TOOLS = [
    {
        "name": "count_active_users_by_role",
        "description": (
            "Retourne le nombre d'utilisateurs actifs de la plateforme, "
            "regroupés par rôle (PROPRIETAIRE, AGENT, TRANSPORTEUR, etc.)."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_transaction_volume_this_month",
        "description": (
            "Retourne le volume total des transactions du mois calendaire "
            "en cours (montant total et nombre), regroupées par type "
            "(COMMISSION, PAYOUT, ESCROW_RELEASE)."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_commission_summary",
        "description": (
            "Retourne le montant total des commissions effectivement "
            "prélevées sur la plateforme, ainsi que les taux de commission "
            "configurés par type de transaction (STORAGE, TRANSPORT)."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_enabled_payment_providers",
        "description": (
            "Retourne la liste des moyens de paiement actuellement activés "
            "sur la plateforme (ex: Wave, Orange Money, PISPI)."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "count_payment_intents_by_status",
        "description": (
            "Retourne le nombre de tentatives de paiement ayant un statut "
            "donné. Utile pour 'combien de paiements ont échoué ?' (statut "
            "TIMEOUT par défaut)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "description": "Statut à filtrer (ex: TIMEOUT, SUCCEEDED). Défaut : TIMEOUT.",
                }
            },
            "required": [],
        },
    },
    {
        "name": "get_most_reserved_products",
        "description": (
            "Retourne les produits agricoles les plus mentionnés dans les "
            "réservations, du plus fréquent au moins fréquent. Utile pour "
            "'quel est le produit le plus stocké/réservé ?'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "description": "Nombre maximum de produits à retourner (défaut : 10).",
                }
            },
            "required": [],
        },
    },
    {
        "name": "get_storage_count_by_region",
        "description": (
            "Retourne le nombre de chambres froides par région, triées de "
            "la région la mieux fournie à la moins fournie."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_reservation_count_by_region",
        "description": (
            "Retourne le nombre de réservations par région, triées de la "
            "région la plus active à la moins active."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_average_occupancy_rate",
        "description": (
            "Retourne le taux d'occupation moyen sur l'ensemble des chambres "
            "froides de la plateforme."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_average_reservation_duration",
        "description": (
            "Retourne la durée moyenne (en jours) des réservations sur la "
            "plateforme."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_average_billing_amount",
        "description": (
            "Retourne le montant moyen des factures sur la plateforme. Peut "
            "être filtré par statut (ex: PAID)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "description": "Statut à filtrer (ex: PAID, PENDING). Ne pas fournir pour tout inclure.",
                }
            },
            "required": [],
        },
    },
    {
        "name": "get_reservations_by_month",
        "description": (
            "Retourne l'évolution du nombre de réservations créées, "
            "regroupées par mois, triées chronologiquement. Utile pour "
            "visualiser une tendance dans le temps."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
]

AGRICULTEUR_TOOLS = [
    {
        "name": "list_available_storages",
        "description": (
            "Retourne les chambres froides disponibles à la location sur "
            "toute la plateforme (capacité restante > 0). Peut être filtré "
            "par région et/ou par produit accepté. Utile pour 'quelles "
            "chambres froides puis-je louer ?'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "region": {
                    "type": "string",
                    "description": "Région à filtrer (ex: Kaolack, Dakar). Optionnel.",
                },
                "product": {
                    "type": "string",
                    "description": "Produit devant être accepté par la chambre froide (ex: Maïs). Optionnel.",
                },
            },
            "required": [],
        },
    },
    {
        "name": "list_my_reservations",
        "description": (
            "Retourne les réservations faites par l'agriculteur connecté "
            "(les chambres froides qu'il a déjà louées ou est en train de "
            "louer), avec leur localisation (ville, région). Utile pour "
            "'où ai-je déjà loué ?' ou 'dans quelle ville se trouve ma "
            "réservation ?'. Peut être filtrée par statut."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "description": (
                        "Statut exact à filtrer (ex: EN_ATTENTE, APPROUVÉ, "
                        "CONFIRMÉ). Ne pas fournir pour tout récupérer."
                    ),
                }
            },
            "required": [],
        },
    },
    {
        "name": "list_available_transporters",
        "description": (
            "Retourne les transporteurs actifs et disponibles pour venir "
            "récupérer la marchandise de l'agriculteur. Peut être filtré "
            "par région."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "region": {
                    "type": "string",
                    "description": "Région à filtrer (ex: Kaolack, Dakar). Optionnel.",
                }
            },
            "required": [],
        },
    },
]

# Mappe chaque nom d'outil vers la vraie fonction Python à exécuter.
# Toutes ces fonctions ont la signature (db, user_id, **kwargs).
TOOL_FUNCTIONS = {
    "count_storages": storage_service.count_storages,
    "get_capacity_summary": storage_service.capacity_summary,
    "get_occupancy_rates": storage_service.occupancy_rates,
    "list_storages": storage_service.list_storages,
    "get_accepted_products": storage_service.accepted_products,
    "get_available_storages": storage_service.available_storages,
    "get_revenue_by_storage": billing_service.revenue_by_storage,
    "get_reservation_status_counts": reservation_service.get_reservation_status_counts,
    "list_reservations": reservation_service.list_reservations,
    "get_reservations_ending_soon": reservation_service.get_reservations_ending_soon,
    "get_disputed_reservations": reservation_service.get_disputed_reservations,
    "get_recent_reservations": reservation_service.get_recent_reservations,
    "get_wallet_summary": finance_service.get_wallet_summary,
    "list_recent_transactions": finance_service.list_recent_transactions,
    "get_pending_billings": finance_service.get_pending_billings,
    "get_commission_paid": finance_service.get_commission_paid,
    "count_storages_in_region": agent_service.count_storages_in_region,
    "list_storages_in_region": agent_service.list_storages_in_region,
    "get_reservation_status_counts_in_region": agent_service.get_reservation_status_counts_in_region,
    "list_pending_reservations_in_region": agent_service.list_pending_reservations_in_region,
    "list_disputed_reservations_in_region": agent_service.list_disputed_reservations_in_region,
    "count_active_users_by_role": admin_service.count_active_users_by_role,
    "get_transaction_volume_this_month": admin_service.get_transaction_volume_this_month,
    "get_commission_summary": admin_service.get_commission_summary,
    "get_enabled_payment_providers": admin_service.get_enabled_payment_providers,
    "count_payment_intents_by_status": admin_service.count_payment_intents_by_status,
    "get_most_reserved_products": admin_service.get_most_reserved_products,
    "get_storage_count_by_region": admin_service.get_storage_count_by_region,
    "get_reservation_count_by_region": admin_service.get_reservation_count_by_region,
    "get_average_occupancy_rate": admin_service.get_average_occupancy_rate,
    "get_average_reservation_duration": admin_service.get_average_reservation_duration,
    "get_average_billing_amount": admin_service.get_average_billing_amount,
    "get_reservations_by_month": admin_service.get_reservations_by_month,
    "list_available_storages": agriculteur_service.list_available_storages,
    "list_my_reservations": agriculteur_service.list_my_reservations,
    "list_available_transporters": agriculteur_service.list_available_transporters,
}


def to_gemini_declarations(tools: list[dict], blocking: bool = False) -> list[dict]:
    """
    Convertit les schémas d'outils (`input_schema`) en déclarations de fonctions
    Gemini (`parameters`). Gemini refuse un objet de paramètres sans propriétés :
    pour un outil sans argument, on omet donc `parameters`.
    `blocking=True` (API Live) : le modèle attend le résultat de l'outil avant de
    répondre ; sans cela, gemini-3.8-live appelle les outils en mode asynchrone.
    """
    declarations = []
    for tool in tools:
        decl = {"name": tool["name"], "description": tool["description"]}
        schema = tool.get("input_schema") or {}
        if schema.get("properties"):
            parameters = {"type": "object", "properties": schema["properties"]}
            if schema.get("required"):
                parameters["required"] = list(schema["required"])
            decl["parameters"] = parameters
        if blocking:
            decl["behavior"] = "BLOCKING"
        declarations.append(decl)
    return declarations
