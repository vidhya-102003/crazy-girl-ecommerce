import razorpay
import json
import hmac
import hashlib

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required

from django.http import JsonResponse, HttpResponseBadRequest
from django.conf import settings
from django.core.mail import send_mail

from .models import Order, OrderItem
from cart.models import Cart


def _get_razorpay_client():
    return razorpay.Client(
        auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET)
    )


def _build_order_items_and_clear_cart(order, cart_items):
    """Create OrderItem records from cart and return formatted item list."""
    item_list = []
    for item in cart_items:
        order_price = (
            item.product.discount_price if item.product.on_sale else item.product.price
        )
        OrderItem.objects.create(
            order=order,
            product=item.product,
            quantity=item.quantity,
            price=order_price,
            size=item.size,
        )
        item_list.append(
            f"{item.product.name} ({item.size}) [Qty: {item.quantity}] - ₹{order_price * item.quantity}"
        )
    cart_items.delete()
    return item_list


def _send_confirmation_email(request, order, item_list):
    """Send order confirmation email to the customer."""
    if not request.user.email:
        return
    subject = f"ORDER CONFIRMED - #{order.pk} | CRAZY GIRL"
    items_str = "\n".join(item_list)
    payment_info = (
        f"Payment ID : {order.razorpay_payment_id}"
        if order.paid
        else "Payment    : Cash on Delivery"
    )
    message = f"""Hi {request.user.username},

Your style upgrade is official! 

Order #{order.pk} has been placed successfully and we're already getting it ready.

DELIVERY DETAILS:
{order.address}
Phone: {order.phone}

ORDER SUMMARY:
{items_str}

TOTAL: ₹{order.total_price}
{payment_info}

We'll drop you an email as soon as your package hits the road.

Stay Bold,
The CRAZY GIRL Team"""
    try:
        send_mail(
            subject,
            message,
            getattr(settings, "DEFAULT_FROM_EMAIL", "no-reply@crazygirl.com"),
            [request.user.email],
            fail_silently=True,
        )
    except Exception as e:
        print(f"Failed to send email: {e}")


# ─────────────────────────────────────────────────────────────
# Checkout page  (GET = show form, POST = handle COD)
# ─────────────────────────────────────────────────────────────
@login_required
def place_order(request):
    cart_items = Cart.objects.filter(user=request.user)

    if not cart_items.exists():
        return redirect("cart_detail")

    total = sum(item.total_price() for item in cart_items)

    if request.method == "POST":
        address = request.POST.get("address", "").strip()
        phone = request.POST.get("phone", "").strip()
        payment_method = request.POST.get("payment_method", "Cash on Delivery")

        if not address or not phone:
            return render(
                request,
                "orders/checkout.html",
                {
                    "cart_items": cart_items,
                    "total": total,
                    "error": "Please provide both address and phone number.",
                    "razorpay_key": settings.RAZORPAY_KEY_ID,
                },
            )

        # ── Cash on Delivery ──────────────────────────────────
        if payment_method == "Cash on Delivery":
            order = Order.objects.create(
                user=request.user,
                total_price=total,
                address=address,
                phone=phone,
                payment_method="Cash on Delivery",
                paid=False,
            )
            item_list = _build_order_items_and_clear_cart(order, cart_items)
            _send_confirmation_email(request, order, item_list)
            return redirect("order_confirmation", pk=order.pk)

    return render(
        request,
        "orders/checkout.html",
        {
            "cart_items": cart_items,
            "total": total,
            "razorpay_key": settings.RAZORPAY_KEY_ID,
        },
    )


# ─────────────────────────────────────────────────────────────
# Create Razorpay order (AJAX)
# ─────────────────────────────────────────────────────────────
@login_required
def create_razorpay_order(request):
    if request.method != "POST":
        return HttpResponseBadRequest("POST required")

    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON"}, status=400)

    address = data.get("address", "").strip()
    phone = data.get("phone", "").strip()

    if not address or not phone:
        return JsonResponse(
            {"error": "Address and phone are required."}, status=400
        )

    cart_items = Cart.objects.filter(user=request.user)
    if not cart_items.exists():
        return JsonResponse({"error": "Cart is empty."}, status=400)

    total = sum(item.total_price() for item in cart_items)
    amount_paise = int(total * 100)  # Razorpay expects amount in paise

    client = _get_razorpay_client()
    try:
        rz_order = client.order.create(
            {
                "amount": amount_paise,
                "currency": "INR",
                "payment_capture": 1,  # auto-capture
            }
        )
    except Exception as e:
        print(f"Razorpay API error: {e}")
        return JsonResponse(
            {
                "error": (
                    "Could not connect to Razorpay. "
                    "Please check your internet connection or use Cash on Delivery."
                )
            },
            status=503,
        )

    # Persist a draft Order so we can attach the Razorpay order id
    order = Order.objects.create(
        user=request.user,
        total_price=total,
        address=address,
        phone=phone,
        payment_method="Razorpay",
        paid=False,
        razorpay_order_id=rz_order["id"],
    )

    return JsonResponse(
        {
            "razorpay_order_id": rz_order["id"],
            "amount": amount_paise,
            "currency": "INR",
            "order_pk": order.pk,
            "name": request.user.get_full_name() or request.user.username,
            "email": request.user.email,
            "phone": phone,
        }
    )



# ─────────────────────────────────────────────────────────────
# Verify payment & finalise order (AJAX / POST from Razorpay callback)
# ─────────────────────────────────────────────────────────────
@login_required
def verify_payment(request):
    if request.method != "POST":
        return HttpResponseBadRequest("POST required")

    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON"}, status=400)

    razorpay_order_id = data.get("razorpay_order_id", "")
    razorpay_payment_id = data.get("razorpay_payment_id", "")
    razorpay_signature = data.get("razorpay_signature", "")
    order_pk = data.get("order_pk")

    # ── Signature verification ────────────────────────────────
    body = f"{razorpay_order_id}|{razorpay_payment_id}"
    expected_signature = hmac.new(
        key=settings.RAZORPAY_KEY_SECRET.encode(),
        msg=body.encode(),
        digestmod=hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(expected_signature, razorpay_signature):
        return JsonResponse({"error": "Payment verification failed."}, status=400)

    # ── Mark order as paid ────────────────────────────────────
    order = get_object_or_404(Order, pk=order_pk, user=request.user)
    order.razorpay_payment_id = razorpay_payment_id
    order.razorpay_signature = razorpay_signature
    order.paid = True
    order.status = "processing"
    order.save()

    # Build order items from still-existing cart items
    cart_items = Cart.objects.filter(user=request.user)
    item_list = _build_order_items_and_clear_cart(order, cart_items)
    _send_confirmation_email(request, order, item_list)

    return JsonResponse({"success": True, "redirect_url": f"/orders/confirmation/{order.pk}/"})


# ─────────────────────────────────────────────────────────────
# Confirmation & History
# ─────────────────────────────────────────────────────────────
@login_required
def order_confirmation(request, pk):
    order = get_object_or_404(Order, pk=pk, user=request.user)
    return render(request, "orders/confirmation.html", {"order": order})


@login_required
def order_history(request):
    orders = Order.objects.filter(user=request.user).order_by("-created_at")
    return render(request, "orders/history.html", {"orders": orders})