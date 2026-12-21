"""Web authentication and REST API controllers."""

from .auth import WardrobeAuth
from .api import WardrobeWebController, register_wardrobe_web_apis

__all__ = [
    "WardrobeAuth",
    "WardrobeWebController",
    "register_wardrobe_web_apis",
]
