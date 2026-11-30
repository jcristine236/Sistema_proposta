from datetime import timedelta

from .models import Licenca, hoje


def menu(request):
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return {}
    ref = hoje()
    pend = Licenca.objects.filter(ativo=True, vencimento__lte=ref + timedelta(days=30)).count()
    return {"menu_pendentes": pend, "hoje": ref}
