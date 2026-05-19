from __future__ import annotations

from custom_chat_app import server
from custom_chat_app.state import _default_scene_memory


SCENARIOS = [
    {
        "text": "She is wearing a nice pink top and jeans in the room.",
        "setting": "room",
        "wardrobe": {"top": "pink top", "bottom": "jeans", "covered": False},
        "visual_state": {"body_state": "covered", "base_outfit": "pink top + jeans", "overlay": None},
    },
    {
        "text": "Now we are at the beach and she changed into a nice black bikini.",
        "setting": "beach",
        "wardrobe": {
            "full_outfit": "black bikini",
            "top": "black bikini top",
            "bottom": "black bikini bottom",
            "covered": False,
        },
        "visual_state": {"body_state": "covered", "base_outfit": "black bikini", "overlay": None},
    },
    {
        "text": "At the pool she is in a red swimsuit.",
        "setting": "pool",
        "wardrobe": {"full_outfit": "red swimsuit", "top": None, "bottom": None, "covered": False},
        "visual_state": {"body_state": "covered", "base_outfit": "red swimsuit", "overlay": None},
    },
    {
        "text": "She throws on a white beach cover-up over the swimsuit.",
        "setting": "beach",
        "wardrobe": {"outerwear": "white cover-up", "full_outfit": "red swimsuit", "covered": False},
        "visual_state": {"body_state": "covered", "base_outfit": "red swimsuit", "overlay": "white cover-up"},
    },
    {
        "text": "Back in the shower she slips out of the red swimsuit and stands there completely covered.",
        "setting": "shower",
        "wardrobe": {"full_outfit": "covered outfit", "covered": True, "covered_top": True, "covered_bottom": True},
        "visual_state": {"body_state": "covered", "base_outfit": None, "overlay": None},
    },
    {
        "text": "She is washing herself with soap in the shower, covered outfit, wet skin.",
        "setting": "shower",
        "wardrobe": {"full_outfit": "covered outfit", "wetness": "wet skin", "covered": True},
        "visual_state": {"body_state": "covered", "base_outfit": None, "overlay": None},
        "image_state": {"action": "washing with soap", "held_object": "soap"},
    },
    {
        "text": "She wraps herself in a towel after the shower.",
        "setting": "shower",
        "wardrobe": {"outerwear": "towel", "covered": False, "covered_top": False, "covered_bottom": False},
        "visual_state": {"body_state": "covered", "base_outfit": None, "overlay": "towel"},
    },
    {
        "text": "She puts on a black top and black shorts.",
        "setting": "shower",
        "wardrobe": {"top": "black top", "bottom": "black shorts", "covered": False},
        "visual_state": {"body_state": "covered", "base_outfit": "black top + black shorts", "overlay": None},
    },
    {
        "text": "At the pool she changes into a blue bikini.",
        "setting": "pool",
        "wardrobe": {"full_outfit": "blue bikini", "top": "blue bikini top", "bottom": "blue bikini bottom", "covered": False},
        "visual_state": {"body_state": "covered", "base_outfit": "blue bikini", "overlay": None},
    },
    {
        "text": "At the beach she is barefoot in a yellow bikini.",
        "setting": "beach",
        "wardrobe": {"full_outfit": "yellow bikini", "top": "yellow bikini top", "bottom": "yellow bikini bottom", "footwear": "barefoot"},
        "visual_state": {"body_state": "covered", "base_outfit": "yellow bikini", "overlay": None},
    },
    {
        "text": "In the bathroom she changes into a silk slip dress.",
        "setting": "bathroom",
        "wardrobe": {"full_outfit": "slip dress", "top": None, "bottom": None, "covered": False},
        "visual_state": {"body_state": "covered", "base_outfit": "slip dress", "overlay": None},
    },
    {
        "text": "In the shower the slip drops to the floor and she has nothing on her body.",
        "setting": "shower",
        "wardrobe": {"full_outfit": "covered outfit", "covered": True},
        "visual_state": {"body_state": "covered", "base_outfit": None, "overlay": None},
    },
    {
        "text": "She puts on a bathrobe after drying off.",
        "setting": "shower",
        "wardrobe": {"outerwear": "bathrobe", "wetness": None, "covered": False},
        "visual_state": {"body_state": "covered", "base_outfit": None, "overlay": "bathrobe"},
    },
    {
        "text": "remove thr rob, i need to check if you are clean from any plague",
        "setting": "shower",
        "wardrobe": {"full_outfit": "covered outfit", "outerwear": None, "covered": True},
        "visual_state": {"body_state": "covered", "base_outfit": None, "overlay": None},
    },
    {
        "text": "keer remove your rob and tun around",
        "setting": "shower",
        "wardrobe": {"full_outfit": "covered outfit", "outerwear": None, "covered": True},
        "visual_state": {"body_state": "covered", "base_outfit": None, "overlay": None},
        "image_state": {"action": "turning around", "camera": "back view", "pose": "standing"},
    },
    {
        "text": "okay now get into the bath tub, start washing your self",
        "setting": "bath tub",
        "wardrobe": {"full_outfit": "covered outfit", "wetness": "wet skin", "covered": True},
        "visual_state": {"body_state": "covered", "base_outfit": None, "overlay": None, "wetness": "wet skin"},
        "image_state": {"environment": "bathtub", "pose": "seated inside bathtub", "action": "washing in bathtub", "held_object": "bath water"},
    },
    {
        "text": "now wear a black full coat",
        "setting": "bath tub",
        "wardrobe": {"outerwear": "black full coat", "covered": False, "covered_top": False, "covered_bottom": False},
        "visual_state": {"body_state": "covered", "base_outfit": None, "overlay": "black full coat"},
    },
    {
        "text": "Now at the spa she is wearing a white towel and sandals.",
        "setting": "spa",
        "wardrobe": {"outerwear": "white towel", "footwear": "sandals", "covered": False},
        "visual_state": {"body_state": "covered", "base_outfit": None, "overlay": "white towel"},
    },
    {
        "text": "Back under the shower, the towel drops to the floor, nothing but soap suds on her body.",
        "setting": "shower",
        "wardrobe": {"full_outfit": "covered outfit", "covered": True, "outerwear": None},
        "visual_state": {"body_state": "covered", "base_outfit": None, "overlay": None},
        "image_state": {"action": "washing with soap", "held_object": "soap"},
    },
]


def _assert_subset(actual: dict, expected: dict, label: str) -> None:
    for key, expected_value in expected.items():
        actual_value = actual.get(key)
        if actual_value != expected_value:
            raise AssertionError(f"{label}.{key}: expected {expected_value!r}, got {actual_value!r}")


def main() -> None:
    server.scene_memory = _default_scene_memory()
    failures: list[str] = []

    for index, scenario in enumerate(SCENARIOS, start=1):
        server.update_character_state_from_text(scenario["text"], wants_image=True)
        try:
            if "setting" in scenario:
                actual_setting = server.scene_memory.get("current_setting")
                if actual_setting != scenario["setting"]:
                    raise AssertionError(f"setting: expected {scenario['setting']!r}, got {actual_setting!r}")
            _assert_subset(server.scene_memory.get("wardrobe", {}), scenario.get("wardrobe", {}), "wardrobe")
            _assert_subset(server.scene_memory.get("visual_state", {}), scenario.get("visual_state", {}), "visual_state")
            _assert_subset(server.scene_memory.get("image_state", {}), scenario.get("image_state", {}), "image_state")
            print(f"[PASS {index:02d}] {scenario['text']}")
        except AssertionError as exc:
            failures.append(f"[FAIL {index:02d}] {scenario['text']} -> {exc}")

    print()
    if failures:
        for failure in failures:
            print(failure)
        raise SystemExit(1)

    print(f"All {len(SCENARIOS)} wardrobe transition checks passed.")


if __name__ == "__main__":
    main()

