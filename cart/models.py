from django.db import models

# Create your models here.
from django.db import models
from django.contrib.auth.models import User
from store.models import Product

SIZE_CHOICES = [
    ('XS', 'XS'),
    ('S', 'S'),
    ('M', 'M'),
    ('L', 'L'),
    ('XL', 'XL'),
    ('XXL', 'XXL'),
]

class Cart(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    quantity = models.IntegerField(default=1)
    size = models.CharField(max_length=5, choices=SIZE_CHOICES, default='M')

    def __str__(self):
        return f"{self.user.username} - {self.product.name} ({self.size})"

    def total_price(self):
        if self.product.on_sale:
            return self.product.discount_price * self.quantity
        return self.product.price * self.quantity