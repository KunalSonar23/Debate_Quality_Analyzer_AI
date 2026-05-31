def fetch_debate_data():
    # Fallback sample debates to ensure the UI is never empty
    fallback_speeches = [
        {
            "speaker": "Lok Sabha TV",
            "topic": "Discussion on Climate Change Mitigation",
            "speech": "The house today discussed the urgent need for transition to renewable energy. Members raised concerns about the rising sea levels and the impact on coastal communities. The government highlighted its initiatives in solar energy production and international collaborations."
        },
        {
            "speaker": "Rajya Sabha TV",
            "topic": "Digital India and Cybersecurity Bill",
            "speech": "The proposed bill aims to strengthen the digital infrastructure of the country while ensuring the privacy of citizens. Debate focused on the balance between national security and individual rights in the digital age."
        },
        {
            "speaker": "Indian Parliament Archives",
            "topic": "Economic Reform Policy Debate",
            "speech": "A comprehensive review of the current economic policies was conducted. The discussion revolved around industrial growth, inflation control, and the expansion of the social safety net for vulnerable populations."
        }
    ]

    try:
        import requests
    except ImportError:
        # If requests is not installed, return fallbacks immediately
        return fallback_speeches

    url = "https://newsapi.org/v2/everything?q=parliament debate India&apiKey=32a586f9b5c349c785a77a1865c22b03"
    
    try:
        response = requests.get(url, timeout=10)
        response.raise_for_status()
        data = response.json()
        articles = data.get("articles", [])
        
        if not articles:
            return fallback_speeches

        speeches = []
        for article in articles[:10]:
            speeches.append({
                "speaker": article.get("source", {}).get("name", "Unknown"),
                "topic": article.get("title", "Untitled"),
                "speech": article.get("description", article.get("content", "No content available."))
            })
        return speeches

    except Exception:
        # On any network or API error, return fallbacks
        return fallback_speeches