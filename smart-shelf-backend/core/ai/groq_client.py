import os
import json
import logging
import re
from groq import Groq

logger = logging.getLogger(__name__)


def generate_fallback_recipes(ingredient_names):
    """
    Returns clean, structured fallback recipes if Groq API key is not configured or API call fails.
    """
    ingredients_str = ", ".join(ingredient_names) if ingredient_names else "Fresh Ingredients"
    primary = ingredient_names[0] if ingredient_names else "Fresh Veggie"
    secondary = ingredient_names[1] if len(ingredient_names) > 1 else "Herbs & Seasoning"

    return [
        {
            "title": f"Savory 10-Minute {primary} Skillet",
            "ingredients_used": ingredient_names[:3] if ingredient_names else [primary],
            "steps": [
                f"Chop and prepare {ingredients_str} into bite-sized pieces.",
                "Heat 1 tbsp olive oil or butter in a skillet over medium heat.",
                f"Sauté {primary} and {secondary} for 5 to 7 minutes until fragrant and golden.",
                "Season with salt, black pepper, and herbs to taste. Serve warm immediately!"
            ]
        },
        {
            "title": f"Fresh Harvest {primary} Bowl / Toast",
            "ingredients_used": ingredient_names,
            "steps": [
                f"Gently warm or toast your base ingredients.",
                f"Layer with freshly sliced {ingredients_str}.",
                "Drizzle with a light dressing of olive oil, lemon juice, or honey.",
                "Enjoy fresh to make the most of your ingredients before expiry!"
            ]
        }
    ]


PRIMARY_GROQ_MODELS = [
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
]

EXCLUDED_MODEL_KEYWORDS = (
    "whisper",
    "orpheus",
    "prompt-guard",
    "safeguard",
    "guard",
    "embed",
    "tts",
    "audio",
    "vision-preview",
)


def _get_candidate_models(client, failed_models=None):
    """
    Returns preferred active Groq chat models, and can discover live models from
    Groq's API if the primary list fails (protects against model deprecations).
    """
    failed = set(failed_models or [])
    if failed_models is None:
        return [m for m in PRIMARY_GROQ_MODELS if m not in failed]

    discovered = []
    try:
        model_list = client.models.list()
        for m in getattr(model_list, "data", []):
            mid = getattr(m, "id", "")
            if not mid or mid in failed:
                continue
            low = mid.lower()
            if any(bad in low for bad in EXCLUDED_MODEL_KEYWORDS):
                continue
            discovered.append(mid)
    except Exception as e:
        logger.warning(f"Failed to list Groq models: {str(e)}")
    return discovered


def _call_groq_with_fallback(client, messages, temperature=0.7, max_tokens=1500, response_format=None):
    """
    Tries primary Groq models first, then auto-discovers any active text model if needed.
    """
    tried = []
    kwargs = {"temperature": temperature, "max_tokens": max_tokens}
    if response_format is not None:
        kwargs["response_format"] = response_format

    for m in PRIMARY_GROQ_MODELS:
        tried.append(m)
        try:
            completion = client.chat.completions.create(
                messages=messages,
                model=m,
                **kwargs,
            )
            content = (
                completion.choices[0].message.content
                if completion and completion.choices and completion.choices[0].message
                else None
            )
            if content and content.strip():
                return content.strip()
        except Exception as me:
            logger.warning(f"Groq model {m} failed: {str(me)}")

    # Dynamic discovery fallback in case Groq deprecated/rotated primary models
    for m in _get_candidate_models(client, failed_models=tried):
        try:
            completion = client.chat.completions.create(
                messages=messages,
                model=m,
                **kwargs,
            )
            content = (
                completion.choices[0].message.content
                if completion and completion.choices and completion.choices[0].message
                else None
            )
            if content and content.strip():
                return content.strip()
        except Exception as me:
            logger.warning(f"Discovered Groq model {m} failed: {str(me)}")

    return None


def generate_recipes_from_ingredients(ingredient_names):
    """
    Sends ingredient names to Groq API asking for 2-3 simple recipes.
    Handles all errors gracefully without raising raw server errors.
    """
    if not ingredient_names:
        return []

    groq_api_key = os.getenv('GROQ_API_KEY')
    if not groq_api_key or groq_api_key.startswith('your_'):
        logger.info("[GROQ DEV MOCK] GROQ_API_KEY not configured. Returning fallback recipes.")
        return generate_fallback_recipes(ingredient_names)

    prompt = (
        f"You are a helpful culinary AI assistant. The user has the following near-expiry ingredients: "
        f"{', '.join(ingredient_names)}. "
        f"Suggest 2 to 3 simple, easy-to-cook recipes using these ingredients. "
        f"Return ONLY a JSON object with a 'recipes' key containing an array of objects. "
        f"Each recipe object must contain exactly: "
        f"'title' (string), 'ingredients_used' (array of strings), and 'steps' (array of string steps)."
    )

    try:
        client = Groq(api_key=groq_api_key)
        response_content = _call_groq_with_fallback(
            client,
            messages=[
                {"role": "system", "content": "You are a professional chef assistant providing JSON outputs."},
                {"role": "user", "content": prompt}
            ],
            temperature=0.7,
            max_tokens=1500,
            response_format={"type": "json_object"}
        )

        if not response_content:
            return generate_fallback_recipes(ingredient_names)

        parsed = json.loads(response_content)
        recipes = parsed.get('recipes', [])

        if isinstance(recipes, list) and len(recipes) > 0:
            return recipes
        return generate_fallback_recipes(ingredient_names)

    except Exception as e:
        logger.error(f"Groq API call failed: {str(e)}")
        return generate_fallback_recipes(ingredient_names)


def _generate_smart_chef_reply(user_query, customer_inventory=None):
    """
    Rich, contextual culinary AI engine that answers recipe, cooking, and food storage
    inquiries when external cloud LLM APIs are unreachable or unconfigured.
    """
    query = (user_query or "").lower().strip()
    inv = [item.strip() for item in (customer_inventory or []) if item and item.strip()]
    inv_str = ", ".join(inv) if inv else "your purchased pantry items"

    # 1. Quick dinner / 15-minute meal
    if "quick dinner" in query or "15-minute" in query or "15 minute" in query or "dinner" in query:
        if inv and any("bread" in i.lower() for i in inv) and any("milk" in i.lower() for i in inv):
            return (
                "### 👨‍🍳 Chef Smarty's 15-Minute Gourmet Dinner: Creamy Savory Bread Pudding\n\n"
                f"Since you have **{inv_str}** in your kitchen, here is an ultra-fast, comforting dinner you can make in 15 minutes!\n\n"
                "#### ⏱️ Time: Prep 5 mins | Cook 10 mins\n\n"
                "#### 🛒 Ingredients:\n"
                "- 3-4 slices of **Bread** (cubed)\n"
                "- 1 cup of **Milk** (warmed)\n"
                "- 1 tbsp Butter or olive oil\n"
                "- 1 clove Garlic (finely minced)\n"
                "- Salt, black pepper & chili flakes to taste\n"
                "- Optional: Grated cheese or mixed herbs\n\n"
                "#### 🍳 Step-by-Step Instructions:\n"
                "1. **Sauté the Garlic**: Heat butter in a non-stick skillet over medium flame. Sauté minced garlic for 30 seconds until aromatic.\n"
                "2. **Toast the Bread**: Toss in the bread cubes and toast for 2-3 minutes until lightly golden and crispy on the edges.\n"
                "3. **Add the Milk Sauce**: Whisk salt and black pepper into the warm milk. Pour gently over the toasted bread.\n"
                "4. **Simmer & Melt**: Reduce heat to low, cover with a lid, and let it simmer for 3 minutes until the bread absorbs the savory milk sauce.\n"
                "5. **Serve**: Sprinkle with chili flakes, herbs, and cheese if available. Enjoy hot and delicious!\n\n"
                "💡 *Chef Tip: This is one of the best culinary techniques to consume bread and milk before their expiration date!*"
            )
        else:
            return (
                "### 👨‍🍳 Chef Smarty's 15-Minute Skillet Garlic-Herb Pasta / Stir-Fry\n\n"
                "Here is a lightning-fast, restaurant-quality dinner you can whip up in just 15 minutes!\n\n"
                "#### ⏱️ Time: Prep 5 mins | Cook 10 mins\n\n"
                "#### 🛒 Ingredients:\n"
                "- 1 portion of pasta, noodles, or leftover rice\n"
                "- 2 tbsp Olive oil or butter\n"
                "- 3 cloves Garlic (thinly sliced)\n"
                "- Any fresh vegetables from your kitchen (bell peppers, onions, spinach, or tomatoes)\n"
                "- Salt, black pepper, and oregano / red pepper flakes\n\n"
                "#### 🍳 Step-by-Step Instructions:\n"
                "1. **Boil**: Cook pasta/noodles in salted boiling water for 8 minutes (skip if using rice or bread).\n"
                "2. **Infuse**: In a pan, gently warm olive oil with sliced garlic on medium-low until lightly golden.\n"
                "3. **Toss**: Add your chopped vegetables and sauté vigorously for 3 minutes to keep them crisp.\n"
                "4. **Combine**: Add your drained pasta or grains into the skillet. Toss well with a splash of pasta water.\n"
                "5. **Finish**: Season with salt, pepper, and herbs. Serve immediately with a dash of parmesan or chili flakes!\n\n"
                "💡 *Chef Tip: Keeping a hot skillet and quick tossing preserves vegetable nutrients and gives great texture!*"
            )

    # 2. Cooking with purchased items / inventory
    if "purchased" in query or "cook with my" in query or "my items" in query or "kitchen" in query:
        if inv:
            items_bullet = "\n".join([f"- **{item}**" for item in inv])
            first_item = inv[0]
            second_item = inv[1] if len(inv) > 1 else inv[0]
            last_item = inv[-1]
            return (
                f"### 👨‍🍳 Recipes Tailored for Your Kitchen Inventory\n\n"
                f"I checked your current inventory and found:\n{items_bullet}\n\n"
                "Here are two delicious ways to use them up today:\n\n"
                f"#### Recipe 1: Quick Chef's Skillet with {first_item} & {second_item}\n"
                f"- **Prep time**: 5 minutes | **Cook time**: 8 minutes\n"
                f"- **Method**: Prep **{first_item}** and **{second_item}** into bite-sized pieces. Sauté garlic and onions in 1 tbsp oil or butter, toss in your main ingredients with cumin, chili flakes, salt, and pepper, and cook until warm and flavorful.\n\n"
                f"#### Recipe 2: Zero-Waste {last_item} Fusion Bowl\n"
                f"- **Prep time**: 5 minutes | **Cook time**: 7 minutes\n"
                f"- **Method**: Pair **{last_item}** with fresh herbs, lemon juice, and a quick spice tempering (mustard seeds, paprika, or oregano) to create a satisfying meal before expiry.\n\n"
                "💡 *Smart Shelf Tip: Using your items within the next 48 hours ensures maximum freshness, nutrients, and zero food waste!*"
            )
        else:
            return (
                "### 👨‍🍳 Cooking with Your Purchased Items\n\n"
                "You haven't logged any items in your kitchen inventory yet! Once you checkout at the Smart Shelf POS or log in, "
                "I can automatically read your items and generate custom, zero-waste recipes for them.\n\n"
                "Tell me: **What ingredients do you currently have in your kitchen right now?** (e.g. Milk, Eggs, Bread, Tomatoes, Rice, Potatoes) "
                "and I'll create a step-by-step gourmet recipe for you instantly!"
            )

    # 3. Healthy breakfast
    if "breakfast" in query or "morning" in query or "healthy" in query:
        return (
            "### 👨‍🍳 Chef Smarty's Energizing 10-Minute Breakfast Ideas\n\n"
            "Here are two nutrient-dense, high-energy breakfasts that take less than 10 minutes:\n\n"
            "#### 1. Creamy Oatmeal Bowl with Fruit & Nuts 🥣\n"
            "- **Ingredients**: 1 cup rolled oats, 1 cup milk, 1 sliced banana or apple, 1 tsp honey, pinch of cinnamon.\n"
            "- **Steps**: Simmer oats with milk in a pot for 4-5 minutes until thick and creamy. Top with sliced fruit, nuts, and a drizzle of honey. Packed with fiber and sustained energy!\n\n"
            "#### 2. Golden Herb & Cheese Omelet / Scramble 🍳\n"
            "- **Ingredients**: 2 eggs, 2 tbsp milk, chopped coriander/spinach, salt & black pepper, 1 slice toasted bread.\n"
            "- **Steps**: Whisk eggs with milk until frothy. Pour into a heated greased pan, fold in fresh greens and cheese, cook for 3 minutes, and serve warm with toasted bread.\n\n"
            "💡 *Chef Tip: Adding 2 tablespoons of milk when beating eggs makes them significantly fluffier and softer!*"
        )

    # 4. Storage tips / prevent food expiry
    if "store" in query or "expiry" in query or "prevent" in query or "fresh" in query or "shelf" in query or "longer" in query:
        return (
            "### 💡 Chef Smarty's Pro Food Storage & Expiry Prevention Guide\n\n"
            "Extend the shelf life of your groceries and prevent food waste with these proven commercial kitchen techniques:\n\n"
            "1. **Milk & Dairy**: Never store milk in the refrigerator door! The door fluctuates in temperature every time it opens. Store milk on the middle or bottom back shelf where the temperature is coldest and most stable.\n"
            "2. **Bread & Bakery**: Bread goes stale fastest in the refrigerator due to starch retrogradation. Keep bread at room temperature in a breadbox for 3-4 days, or **freeze sliced bread** in a ziplock bag — it stays fresh for up to 3 months and toasts straight from the freezer!\n"
            "3. **Fresh Herbs & Leafy Greens**: Trim stems and place herbs like coriander or parsley in a glass of water (like a bouquet) with a loose plastic bag on top. Store greens wrapped in dry paper towels inside an airtight container.\n"
            "4. **Apples & Bananas**: Keep bananas and apples away from other produce. They emit high levels of ethylene gas which accelerates ripening and spoils nearby vegetables.\n"
            "5. **FIFO Rule (First In, First Out)**: Always place newly purchased groceries behind older ones so you naturally consume items approaching their expiry date first!"
        )

    # 5. Specific items search
    if "milk" in query:
        return (
            "### 🥛 Delicious Ways to Use Fresh Milk Before Expiry\n\n"
            "1. **Quick Homemade Paneer / Cottage Cheese**: Bring 1 liter of milk to a gentle boil, stir in 2 tbsp lemon juice or vinegar, and watch curds separate. Strain through a cloth — fresh preservative-free paneer in 10 minutes!\n"
            "2. **Golden Turmeric Latte (Haldi Doodh)**: Warm 1 cup milk with 1/2 tsp turmeric, a pinch of black pepper, ginger, and honey. Boosts immunity and promotes restful sleep.\n"
            "3. **Creamy White Sauce (Béchamel) for Pasta**: Melt 2 tbsp butter, whisk in 2 tbsp flour for 1 minute, then gradually whisk in 1.5 cups milk until silky and thick. Season with salt, pepper, and nutmeg!"
        )

    if "bread" in query:
        return (
            "### 🍞 Creative Ways to Use Sliced Bread Before Expiry\n\n"
            "1. **Crispy Garlic Bread Croutons**: Cut bread into cubes, toss with olive oil, garlic powder, and oregano. Bake at 180°C (350°F) for 10 minutes. Store in an airtight jar for soups and salads!\n"
            "2. **Classic French Toast**: Whisk 1 egg with 1/4 cup milk and cinnamon. Dip bread and fry in butter until golden.\n"
            "3. **Indian Masala Bread Upma**: Tear bread into pieces. Sauté mustard seeds, curry leaves, onions, green chilies, and tomatoes. Toss in the bread and garnish with coriander for a 7-minute snack!"
        )

    # Default friendly chef response
    clean_user = re.sub(r'[^\w\s]', '', user_query).strip()
    return (
        f"### 👨‍🍳 Chef Smarty at Your Service!\n\n"
        f"I'm delighted to help you with **'{clean_user}'**!\n\n"
        f"Here is my chef recommendation for preparing a delicious dish:\n"
        f"- **Recommended Pairing**: Use fresh herbs, garlic, and a quality oil (olive oil or butter) as your flavor foundation.\n"
        f"- **Cooking Technique**: Medium heat sautéing preserves natural flavors, juices, and vitamins without scorching.\n"
        f"- **Zero-Waste Tip**: If you have near-expiry ingredients like milk, bread, or fresh veggies, combine them into a quick skillet bake or frittata to reduce food waste.\n\n"
        f"Tell me which specific ingredients or cuisine style (Italian, Indian, Asian, Quick Snacks) you prefer, and I'll write out full step-by-step measurements and instructions!"
    )


def chat_with_recipe_assistant(messages, customer_inventory=None):
    """
    Sends conversation history to Groq API for interactive ChatGPT-style cooking chat.
    Injects customer inventory context if available.
    Falls back seamlessly to smart culinary intelligence if API is unavailable or rate-limited.
    """
    groq_api_key = os.getenv('GROQ_API_KEY')
    last_user_msg = ""
    for m in reversed(messages):
        if isinstance(m, dict) and m.get('role') == 'user':
            last_user_msg = m.get('content', '')
            break

    inventory_context = ""
    if customer_inventory and len(customer_inventory) > 0:
        inventory_str = ", ".join(customer_inventory)
        inventory_context = f" The customer currently has these items in their purchased inventory: {inventory_str}."

    system_prompt = (
        "You are Chef Smarty 👨‍🍳, a friendly, world-class culinary AI assistant for Smart Shelf. "
        "You help users with cooking tips, delicious recipe ideas, ingredient substitutions, step-by-step instructions, and meal planning. "
        f"{inventory_context} "
        "Keep your tone warm, encouraging, and helpful. Use clear markdown formatting, bullet points, and emojis."
    )

    full_messages = [{"role": "system", "content": system_prompt}]
    for msg in messages:
        if isinstance(msg, dict) and 'role' in msg and 'content' in msg:
            role = 'assistant' if msg['role'] == 'assistant' else 'user'
            full_messages.append({"role": role, "content": msg['content']})

    if groq_api_key and not groq_api_key.startswith('your_'):
        try:
            client = Groq(api_key=groq_api_key)
            reply = _call_groq_with_fallback(
                client,
                messages=full_messages,
                temperature=0.7,
                max_tokens=1500
            )
            if reply:
                return reply

        except Exception as e:
            logger.error(f"Groq Chat API call failed: {str(e)}")

    # Intelligent context-aware Chef Smarty response
    return _generate_smart_chef_reply(last_user_msg, customer_inventory=customer_inventory)
