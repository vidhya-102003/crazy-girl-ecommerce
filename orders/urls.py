from django.urls import path
from . import views

urlpatterns = [
    path('place/', views.place_order, name='place_order'),
    path('confirmation/<int:pk>/', views.order_confirmation, name='order_confirmation'),
    path('history/', views.order_history, name='order_history'),

    # Razorpay endpoints
    path('razorpay/create/', views.create_razorpay_order, name='razorpay_create_order'),
    path('razorpay/verify/', views.verify_payment, name='razorpay_verify_payment'),
]