from django.shortcuts import render, get_object_or_404, redirect
from django.http import JsonResponse
from django.contrib.auth.decorators import login_required
from .models import Product, Category, Wishlist

from django.db.models import Count, Avg

def home(request):
    products = Product.objects.all()
    categories = Category.objects.all()

    # Search
    query = request.GET.get('q')
    if query:
        products = products.filter(name__icontains=query)

    # Category filter
    category_id = request.GET.get('category')
    if category_id:
        products = products.filter(category__id=category_id)

    # Price filter
    min_price = request.GET.get('min_price')
    max_price = request.GET.get('max_price')
    if min_price:
        products = products.filter(price__gte=min_price)
    if max_price:
        products = products.filter(price__lte=max_price)

    # Stock filter
    in_stock = request.GET.get('in_stock')
    if in_stock == 'on':
        products = products.filter(stock__gt=0)

    # Sorting
    sort_by = request.GET.get('sort')
    if sort_by == 'price_low':
        products = products.order_by('price')
    elif sort_by == 'price_high':
        products = products.order_by('-price')
    elif sort_by == 'newest':
        products = products.order_by('-created_at')

    # Special Tabs: New Drops & Trending
    tab = request.GET.get('tab')
    if tab == 'new_drops':
        products = products.order_by('-created_at')
    elif tab == 'trending':
        products = products.annotate(
            review_count=Count('reviews'),
            avg_rating=Avg('reviews__rating')
        ).order_by('-avg_rating', '-review_count')

    # Wishlist IDs
    wished_ids = set()
    if request.user.is_authenticated:
        wished_ids = set(Wishlist.objects.filter(user=request.user).values_list('product_id', flat=True))

    # Get Featured Products for the Hero Carousel
    featured_products = Product.objects.filter(is_featured=True)[:5]
    if not featured_products.exists():
        featured_products = Product.objects.all().order_by('-created_at')[:3]

    return render(request, 'store/home.html', {
        'products': products,
        'featured_products': featured_products,
        'categories': categories,
        'query': query,
        'selected_category': category_id,
        'min_price': min_price,
        'max_price': max_price,
        'in_stock': in_stock,
        'wished_ids': wished_ids,
        'current_tab': tab,
        'current_sort': sort_by,
    })

def product_detail(request, pk):
    product = get_object_or_404(Product, pk=pk)
    sizes = Product.AVAILABLE_SIZES
    
    # Related products
    related_products = Product.objects.filter(category=product.category).exclude(pk=pk)[:4]
    
    # Reviews
    reviews = product.reviews.all()
    avg_rating = product.average_rating()
    
    is_wished = False
    cart_count = 0
    wished_ids = set()
    if request.user.is_authenticated:
        is_wished = Wishlist.objects.filter(user=request.user, product=product).exists()
        wished_ids = set(Wishlist.objects.filter(user=request.user).values_list('product_id', flat=True))
        from cart.models import Cart
        cart_count = Cart.objects.filter(user=request.user).count()
        
    return render(request, 'store/product_detail.html', {
        'product': product,
        'sizes': sizes,
        'is_wished': is_wished,
        'wished_ids': wished_ids,
        'related_products': related_products,
        'cart_count': cart_count,
        'reviews': reviews,
        'avg_rating': avg_rating,
        'stars': range(1, 6),
    })

@login_required
def submit_review(request, pk):
    if request.method == 'POST':
        product = get_object_or_404(Product, pk=pk)
        rating = request.POST.get('rating')
        comment = request.POST.get('comment')
        
        from .models import Review
        Review.objects.create(
            product=product,
            user=request.user,
            rating=rating,
            comment=comment
        )
    return redirect('product_detail', pk=pk)

@login_required
def toggle_wishlist(request, pk):
    product = get_object_or_404(Product, pk=pk)
    wishlist_item, created = Wishlist.objects.get_or_create(user=request.user, product=product)
    
    action = "added"
    if not created:
        wishlist_item.delete()
        action = "removed"
    
    if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.POST.get('ajax') == 'true':
        return JsonResponse({'status': 'success', 'action': action})
        
    next_url = request.POST.get('next', '/')
    return redirect(next_url)

@login_required
def wishlist_view(request):
    items = Wishlist.objects.filter(user=request.user).select_related('product')
    return render(request, 'store/wishlist.html', {'items': items})