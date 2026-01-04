"""
Example: Competitor Selection Pipeline with X-Ray Instrumentation

This demonstrates a full instrumentation of a multi-step pipeline using the X-Ray SDK.
Run with: python competitor_selection.py
"""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'sdk', 'python'))

from xray import XRayClient, StepType, ReasoningType
import random
import hashlib


def generate_product_id(name: str) -> str:
    """Generate a stable product ID from name."""
    return hashlib.md5(name.encode()).hexdigest()[:8]


# Simulated product database
PRODUCT_CATALOG = [
    {"id": "prod_001", "name": "iPhone 15 Pro Case - Clear", "category": "Phone Accessories", "price": 29.99, "rating": 4.5, "reviews": 1250},
    {"id": "prod_002", "name": "Samsung Galaxy S24 Case", "category": "Phone Accessories", "price": 24.99, "rating": 4.3, "reviews": 890},
    {"id": "prod_003", "name": "Laptop Stand Aluminum", "category": "Office Supplies", "price": 45.00, "rating": 4.7, "reviews": 2100},
    {"id": "prod_004", "name": "USB-C Hub 7-in-1", "category": "Computer Accessories", "price": 35.00, "rating": 4.2, "reviews": 560},
    {"id": "prod_005", "name": "Wireless Charger Pad", "category": "Phone Accessories", "price": 19.99, "rating": 4.0, "reviews": 780},
    {"id": "prod_006", "name": "Phone Case Premium Leather", "category": "Phone Accessories", "price": 49.99, "rating": 4.8, "reviews": 3200},
    {"id": "prod_007", "name": "iPad Pro Case 12.9", "category": "Tablet Accessories", "price": 59.99, "rating": 4.6, "reviews": 1800},
    {"id": "prod_008", "name": "MacBook Air Case", "category": "Laptop Accessories", "price": 39.99, "rating": 4.4, "reviews": 920},
    {"id": "prod_009", "name": "AirPods Pro Case", "category": "Phone Accessories", "price": 14.99, "rating": 4.1, "reviews": 450},
    {"id": "prod_010", "name": "Phone Grip Ring Holder", "category": "Phone Accessories", "price": 9.99, "rating": 3.9, "reviews": 2800},
]


def simulate_llm_keyword_generation(product_title: str, category: str) -> dict:
    """Simulate LLM generating search keywords."""
    # In reality, this would call an LLM
    base_keywords = product_title.lower().split()
    category_keywords = category.lower().split()
    
    return {
        "keywords": base_keywords + category_keywords,
        "confidence": random.uniform(0.7, 0.95),
        "model": "gpt-4o",
    }


def simulate_search(keywords: list) -> list:
    """Simulate searching the product catalog."""
    # Return all products (simulating a broad search)
    return PRODUCT_CATALOG.copy()


def apply_filters(candidates: list, criteria: dict) -> tuple:
    """Apply filtering criteria to candidates."""
    filtered = []
    rejections = []
    
    for candidate in candidates:
        rejection_reasons = []
        
        # Category filter
        if criteria.get("category") and candidate["category"] != criteria["category"]:
            rejection_reasons.append("category_mismatch")
        
        # Price range filter
        if criteria.get("min_price") and candidate["price"] < criteria["min_price"]:
            rejection_reasons.append("price_too_low")
        if criteria.get("max_price") and candidate["price"] > criteria["max_price"]:
            rejection_reasons.append("price_too_high")
        
        # Rating filter
        if criteria.get("min_rating") and candidate["rating"] < criteria["min_rating"]:
            rejection_reasons.append("low_rating")
        
        # Review count filter
        if criteria.get("min_reviews") and candidate["reviews"] < criteria["min_reviews"]:
            rejection_reasons.append("insufficient_reviews")
        
        if rejection_reasons:
            rejections.append({
                **candidate,
                "reason": rejection_reasons[0],  # Primary reason
                "all_reasons": rejection_reasons,
            })
        else:
            filtered.append(candidate)
    
    return filtered, rejections


def simulate_llm_ranking(candidates: list, source_product: dict) -> list:
    """Simulate LLM ranking candidates by relevance."""
    # Add random scores (in reality, LLM would evaluate relevance)
    for candidate in candidates:
        candidate["relevance_score"] = random.uniform(0.5, 1.0)
    
    return sorted(candidates, key=lambda x: x["relevance_score"], reverse=True)


def run_competitor_selection(source_product: dict, xray: XRayClient) -> dict:
    """
    Run the competitor selection pipeline with full X-Ray instrumentation.
    
    This demonstrates:
    - Context managers for step wrapping
    - Candidate tracking with identity preservation
    - Structured reasoning for LLM steps
    - Rejection summaries for filter steps
    """
    
    # Initialize run with context
    with xray.run(
        "competitor_selection",
        pipeline_version="1.0.0",
        context={
            "source_product_id": source_product["id"],
            "source_product_name": source_product["name"],
        },
        tags=["demo", source_product["category"].lower().replace(" ", "_")],
    ) as run:
        
        # Step 1: Generate Keywords (LLM step)
        with run.step("keyword_generation", type=StepType.LLM) as step:
            step.set_input({
                "product_title": source_product["name"],
                "category": source_product["category"],
            })
            
            result = simulate_llm_keyword_generation(
                source_product["name"], 
                source_product["category"]
            )
            
            step.set_output({"keywords": result["keywords"]})
            step.set_reasoning(
                summary=f"Generated {len(result['keywords'])} keywords from product title and category",
                type=ReasoningType.LLM,
                confidence=result["confidence"],
                model=result["model"],
                factors=["title_words", "category_match", "semantic_expansion"],
            )
            
            keywords = result["keywords"]
        
        # Step 2: Search for Candidates
        with run.step("candidate_search", type=StepType.SEARCH) as step:
            step.set_input({"keywords": keywords, "limit": 100})
            
            candidates = simulate_search(keywords)
            
            step.set_candidates_before([], sample_size=0)  # No candidates before search
            step.set_candidates_after(candidates, id_field="id")
            step.set_output({
                "result_count": len(candidates),
                "query": " ".join(keywords[:3]),
            })
            step.set_metadata("search_index", "product_catalog_v2")
        
        # Step 3: Apply Filters
        with run.step("candidate_filtering", type=StepType.FILTER) as step:
            filter_criteria = {
                "category": source_product["category"],
                "min_rating": 4.0,
                "min_reviews": 500,
                "min_price": source_product["price"] * 0.5,
                "max_price": source_product["price"] * 2.0,
            }
            
            step.set_input({"criteria": filter_criteria})
            step.set_candidates_before(candidates, sample_size=20, id_field="id")
            
            filtered, rejections = apply_filters(candidates, filter_criteria)
            
            step.set_candidates_after(filtered, id_field="id")
            step.set_rejections(rejections, reason_field="reason", sample_size=10, id_field="id")
            step.set_output({
                "passed_count": len(filtered),
                "rejected_count": len(rejections),
            })
            step.set_reasoning(
                summary=f"Applied {len(filter_criteria)} filter criteria, "
                        f"eliminated {len(rejections)} of {len(candidates)} candidates",
                type=ReasoningType.RULE,
                confidence=1.0,  # Deterministic rules
                factors=list(filter_criteria.keys()),
            )
        
        # Step 4: LLM Ranking
        with run.step("relevance_ranking", type=StepType.RANK) as step:
            step.set_input({
                "source_product": source_product["name"],
                "candidate_count": len(filtered),
            })
            step.set_candidates_before(filtered, sample_size=20, id_field="id")
            
            ranked = simulate_llm_ranking(filtered, source_product)
            
            step.set_candidates_after(ranked, id_field="id")
            step.set_output({
                "top_3": [
                    {"id": c["id"], "name": c["name"], "score": c["relevance_score"]}
                    for c in ranked[:3]
                ],
            })
            step.set_reasoning(
                summary="Ranked candidates by semantic relevance to source product",
                type=ReasoningType.LLM,
                confidence=random.uniform(0.75, 0.9),
                model="gpt-4o",
            )
            step.set_metadata("scoring_method", "cosine_similarity_llm")
        
        # Step 5: Final Selection
        with run.step("competitor_selection", type=StepType.SELECT) as step:
            step.set_input({"ranked_candidates": len(ranked)})
            step.set_candidates_before(ranked, sample_size=10, id_field="id")
            
            if ranked:
                selected = ranked[0]
                step.set_candidates_after([selected], id_field="id")
                step.set_output({
                    "selected_id": selected["id"],
                    "selected_name": selected["name"],
                    "relevance_score": selected.get("relevance_score"),
                })
                step.set_reasoning(
                    summary=f"Selected '{selected['name']}' as best competitor match",
                    type=ReasoningType.HEURISTIC,
                    confidence=selected.get("relevance_score", 0.8),
                    factors=["highest_relevance_score", "category_match", "price_range"],
                )
            else:
                step.set_candidates_after([])
                step.set_output({"selected_id": None, "error": "no_candidates_remaining"})
                step.set_reasoning(
                    summary="No candidates passed all filters",
                    type=ReasoningType.HEURISTIC,
                    confidence=1.0,
                )
                selected = None
        
        return {
            "run_id": run.id,
            "selected_competitor": selected,
            "pipeline_name": "competitor_selection",
        }


def main():
    """Run the demo."""
    print("=" * 60)
    print("X-Ray SDK Demo: Competitor Selection Pipeline")
    print("=" * 60)
    
    # Initialize X-Ray client
    xray = XRayClient(
        endpoint="http://localhost:8000/v1",
        on_failure="log_and_continue",  # Don't crash if API is down
        enabled=True,
    )
    
    # Source product to find competitors for
    source_product = {
        "id": "seller_001",
        "name": "Premium iPhone 15 Pro Max Case",
        "category": "Phone Accessories",
        "price": 34.99,
    }
    
    print(f"\nSource Product: {source_product['name']}")
    print(f"Category: {source_product['category']}")
    print(f"Price: ${source_product['price']}")
    print("-" * 60)
    
    # Run the pipeline
    result = run_competitor_selection(source_product, xray)
    
    print(f"\nRun ID: {result['run_id']}")
    
    if result["selected_competitor"]:
        competitor = result["selected_competitor"]
        print(f"\nSelected Competitor:")
        print(f"  Name: {competitor['name']}")
        print(f"  Price: ${competitor['price']}")
        print(f"  Rating: {competitor['rating']}")
        print(f"  Relevance Score: {competitor.get('relevance_score', 'N/A'):.2f}")
    else:
        print("\nNo competitor found that matches all criteria.")
    
    print("\n" + "=" * 60)
    print("To view the X-Ray data, query the API:")
    print(f"  curl http://localhost:8000/v1/runs/{result['run_id']}")
    print("=" * 60)


if __name__ == "__main__":
    main()
