from django.urls import path

from agenda import views

urlpatterns = [
    path("admin/agenda/tarefas", views.nova_tarefa),
    path("admin/agenda/tarefas/<str:tid>/concluir", views.concluir_tarefa),
    path("admin/agenda/tarefas/<str:tid>/reabrir", views.reabrir_tarefa),
    path("admin/agenda/tarefas/<str:tid>/adiar", views.adiar_tarefa),
    path("admin/agenda/tarefas/<str:tid>/excluir", views.excluir_tarefa),
    path("admin/agenda/compromissos", views.novo_compromisso),
    path("admin/agenda/compromissos/<str:cid>/cancelar", views.cancelar_compromisso),
]

from agenda.meu_dia import meu_dia  # noqa: E402

urlpatterns.append(path("admin/meu-dia", meu_dia))

from agenda import conexoes  # noqa: E402

urlpatterns += [
    path("admin/minha-agenda", conexoes.pagina),
    path("cal/<str:token>.ics", conexoes.feed),
]
