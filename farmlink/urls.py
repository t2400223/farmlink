from django.contrib.auth.views import LogoutView
from django.urls import path

from . import views

app_name = 'farmlink'
urlpatterns = [
    path('', views.home, name='home'),
    path('login/', views.LoginView.as_view(), name='login'),
    path('logout/', LogoutView.as_view(), name='logout'),
    # 店員
    path('menu/', views.menu, name='menu'),
    path('receive/', views.receive, name='receive'),
    path('receive/confirm/', views.receive_confirm, name='receive_confirm'),
    path('receive/done/<int:pk>/', views.receive_done, name='receive_done'),
    path('sales/', views.sales, name='sales'),
    path('returns/', views.returns, name='returns'),
    path('records/<int:pk>/cancel/', views.cancel, name='cancel'),
    path('stock/', views.stock, name='stock'),
    path('stock/<int:pk>/', views.product_detail, name='product_detail'),
    path('history/', views.history, name='history'),
    path('history/<str:kind>/', views.history_list, name='history_list'),
    path('settle/', views.settle, name='settle'),
    # 農家さん
    path('farmer/', views.farmer_menu, name='farmer_menu'),
    path('farmer/stock/', views.farmer_stock, name='farmer_stock'),
    path('farmer/stock/<int:pk>/', views.farmer_product, name='farmer_product'),
    path('farmer/history/', views.farmer_history, name='farmer_history'),
    path('farmer/history/<str:kind>/', views.farmer_history_list, name='farmer_history_list'),
]
