"""TD-29 notice wording, one complete template per kind and language.

These are deliberately separate from the interface translations: if a template is
missing, the notice is blocked (TC-7.3). It is never filled in from another language.
Placeholders: {parent}, {center}, {lines}. Line templates use {amount}, {overdue},
{student}, {class_name}, {date}, {time}.
"""

TEMPLATES = {
    'fee': {
        'en': {
            'body': 'Dear {parent},\n\nThis is a reminder from {center} about your tuition balance:\n{lines}\n\nThank you for settling the amount at your earliest convenience. For any question, please contact the center.\n\n{center}',
            'line': '- {amount} outstanding',
            'line_overdue': '- {amount} outstanding, of which {overdue} is overdue',
        },
        'fr': {
            'body': 'Bonjour {parent},\n\nVoici un rappel de {center} concernant votre solde de frais de scolarité :\n{lines}\n\nMerci de régler ce montant dès que possible. Pour toute question, n’hésitez pas à contacter le centre.\n\n{center}',
            'line': '- {amount} restant dû',
            'line_overdue': '- {amount} restant dû, dont {overdue} en retard',
        },
        'ar': {
            'body': 'حضرة {parent} المحترم/ة،\n\nهذا تذكير من {center} بخصوص رصيد الأقساط:\n{lines}\n\nنشكركم على تسديد المبلغ في أقرب وقت ممكن. لأي استفسار، يُرجى التواصل مع المركز.\n\n{center}',
            'line': '- {amount} مستحق',
            'line_overdue': '- {amount} مستحق، منها {overdue} متأخر',
        },
    },
    'lesson': {
        'en': {
            'body': 'Dear {parent},\n\nA reminder from {center} about upcoming lessons:\n{lines}\n\nSee you there.\n\n{center}',
            'line': '- {student}: {class_name} on {date} at {time}',
        },
        'fr': {
            'body': 'Bonjour {parent},\n\nUn rappel de {center} concernant les prochains cours :\n{lines}\n\nÀ bientôt.\n\n{center}',
            'line': '- {student} : {class_name} le {date} à {time}',
        },
        'ar': {
            'body': 'حضرة {parent} المحترم/ة،\n\nتذكير من {center} بالدروس القادمة:\n{lines}\n\nإلى اللقاء.\n\n{center}',
            'line': '- {student}: {class_name} بتاريخ {date} الساعة {time}',
        },
    },
}
