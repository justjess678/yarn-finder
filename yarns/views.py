from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_POST
from PIL import Image, ImageDraw, ImageFont

from color.selector import ColorSelector, color_difference
from scrapers import SCRAPERS
from .models import Yarn, YarnType, Favourite

ITEMS_PER_PAGE = 9
MAX_RESULTS = 200
# (width, height): wide for link previews, tall 2:3 for Pinterest.
SWATCH_SIZES = {"preview": (1200, 630), "pin": (1000, 1500)}
_selector = ColorSelector()


def index(request):
    tmp = [cls for cls in SCRAPERS.values() if cls.display_name]
    sources = sorted(tmp, key=lambda cls: cls.display_name)

    context = {
        "yarn_count": Yarn.objects.count(),
        "sources": sources,
        "yarn_types": YarnType.choices,
    }

    # "Edit search" links here with the current search in the query string.
    if ref_color := _hex_to_rgb(request.GET.get("color", "")):
        context["reference_color_hex"] = _rgb_to_hex(ref_color)
        context["filters"] = _parse_filters(request.GET)

    return render(request, "yarns/index.html", context)


def _hex_to_rgb(hex_color: str) -> tuple | None:
    hex_color = hex_color.lstrip("#")
    if len(hex_color) != 6:
        return None
    try:
        return (int(hex_color[0:2], 16), int(hex_color[2:4], 16), int(hex_color[4:6], 16))
    except ValueError:
        return None


def _rgb_to_hex(rgb: tuple) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgb)


def _search_query(color: tuple, filters: dict) -> str:
    """Query string that fully describes a search, so its URL can be shared."""
    return urlencode({"color": _rgb_to_hex(color).lstrip("#"), **filters}, doseq=True)


def _all_source_ids():
    return list(SCRAPERS.keys())


def _parse_filters(params):
    filters = {}
    if fiber := params.get("fiber", "").strip():
        filters["fiber"] = fiber
    if yarn_type := params.get("yarn_type", "").strip():
        filters["yarn_type"] = yarn_type
    brands = params.getlist("brands")
    if brands and set(brands) != set(_all_source_ids()):
        filters["brands"] = brands
    return filters


def _apply_filters(queryset, filters):
    if f := filters.get("fiber"):
        queryset = queryset.filter(fiber__icontains=f)
    if t := filters.get("yarn_type"):
        queryset = queryset.filter(yarn_type=t)
    if brands := filters.get("brands"):
        queryset = queryset.filter(source__in=brands)
    return queryset


def search(request):
    if request.method == "POST":
        ref_file = request.FILES.get("reference_image")
        color_hex = request.POST.get("color_hex", "").strip()

        if ref_file:
            reference_color = _selector.get_color_from_bytes(ref_file.read())
        elif color_hex:
            reference_color = _hex_to_rgb(color_hex)
        else:
            return redirect("index")

        if not reference_color:
            return render(request, "yarns/index.html", {
                "error": "No dominant color found - the image may be entirely white.",
                "yarn_count": Yarn.objects.count(),
                "yarn_types": YarnType.choices,
                "sources": [cls for cls in SCRAPERS.values() if cls.display_name],
            })

        # Redirect so the address bar always holds a shareable URL.
        query = _search_query(reference_color, _parse_filters(request.POST))
        return redirect(f"{reverse('search')}?{query}")

    reference_color = _hex_to_rgb(request.GET.get("color", ""))
    if not reference_color:
        return redirect("index")

    filters = _parse_filters(request.GET)
    yarns = _apply_filters(Yarn.objects.exclude(color_r=None), filters)
    source_names = {cls.source_id: cls.display_name for cls in SCRAPERS.values()}
    results = sorted(
        [
            {
                "yarn": yarn,
                "score": color_difference(reference_color, yarn.dominant_color),
                "source_name": source_names.get(yarn.source, yarn.source),
            }
            for yarn in yarns
        ],
        key=lambda x: x["score"],
    )[:MAX_RESULTS]

    paginator = Paginator(results, ITEMS_PER_PAGE)
    page_obj = paginator.get_page(request.GET.get("page", 1))

    fav_ids = set()
    if request.user.is_authenticated:
        fav_ids = set(
            Favourite.objects.filter(user=request.user).values_list("yarn_id", flat=True)
        )

    query = _search_query(reference_color, filters)

    return render(request, "yarns/results.html", {
        "search_query": query,
        "share_url": request.build_absolute_uri(f"{reverse('search')}?{query}"),
        "share_text": f"Yarn matching the colour {_rgb_to_hex(reference_color)} on YarnPalette",
        "share_image": request.build_absolute_uri(
            reverse("swatch", args=[_rgb_to_hex(reference_color).lstrip("#")])
        ),
        "pin_image": request.build_absolute_uri(
            reverse("swatch_pin", args=[_rgb_to_hex(reference_color).lstrip("#")])
        ),
        "reference_color_hex": _rgb_to_hex(reference_color),
        "page_obj": page_obj,
        "total_count": len(results),
        "reference_color": "rgb({},{},{})".format(*reference_color),
        "filters": filters,
        "fav_ids": fav_ids,
    })


@cache_control(public=True, max_age=60 * 60 * 24 * 30)
def swatch(request, color, shape="preview"):
    rgb = _hex_to_rgb(color)
    if not rgb:
        raise Http404
    width, height = SWATCH_SIZES[shape]
    band = height // 6
    image = Image.new("RGB", (width, height), rgb)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, height - band, width, height), fill="white")
    draw.text((width // 2, height - band // 2), f"{_rgb_to_hex(rgb)}  ·  YarnPalette",
              fill="black", anchor="mm", font=ImageFont.load_default(size=52))
    response = HttpResponse(content_type="image/png")
    image.save(response, "PNG")
    return response


@login_required
@require_POST
def toggle_favourite(request, yarn_id):
    yarn = get_object_or_404(Yarn, pk=yarn_id)
    fav, created = Favourite.objects.get_or_create(user=request.user, yarn=yarn)
    if not created:
        fav.delete()
    return JsonResponse({"starred": created})


@login_required
def profile(request):
    favourites = (
        Favourite.objects.filter(user=request.user)
        .select_related("yarn")
        .order_by("yarn__name")
    )
    return render(request, "yarns/profile.html", {"favourites": favourites})


def privacy(request):
    from django.conf import settings
    return render(request, "yarns/privacy.html", {
        "contact_email": getattr(settings, "CONTACT_EMAIL", "hello@yarnpalette.com"),
    })


def how_it_works(request):
    return render(request, "yarns/how_it_works.html")


def about(request):
    return render(request, "yarns/about.html")


def dye_lots(request):
    return render(request, "yarns/dye_lots.html")


def brands(request):
    return render(request, "yarns/brands.html", {
        "sources": [cls for cls in SCRAPERS.values() if cls.display_name],
    })


def how_to_pick_colours(request):
    return render(request, "yarns/how_to_pick_colours.html")


def robots_txt(request):
    from django.http import HttpResponse
    content = "User-agent: *\nDisallow: /admin/\nDisallow: /accounts/\n"
    return HttpResponse(content, content_type="text/plain")
