import numpy as np
import re
from psycopg.rows import dict_row

if __package__:
    from .database import get_connection
    from .embedder import embed_query
else:
    from database import get_connection
    from embedder import embed_query


def search_evidence(query, top_k=3, min_similarity=0.65):

    if not isinstance(query, str) or not query.strip():
        raise ValueError("검색할 광고 주장이 비어 있습니다.")

    if not isinstance(top_k, int) or top_k < 1:
        raise ValueError("top_k는 양의 정수여야 합니다.")

    query_vector = np.array(
        embed_query(query),
        dtype=np.float32
    )

    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:

            cur.execute("""
                SELECT
                    id,
                    title,
                    publisher,
                    year,
                    category,
                    source_type AS "sourceType",
                    url,
                    content,
                    1 - (embedding <=> %s) AS similarity
                FROM public.evidence_documents
                ORDER BY embedding <=> %s
                LIMIT %s;
            """, (
                query_vector,
                query_vector,
                top_k
            ))

            results = cur.fetchall()

    if min_similarity is not None:
        results = [
            result for result in results
            if result["similarity"] >= min_similarity
        ]

    return results

def normalize_for_matching(value):
    """제품명 및 브랜드 비교를 위한 문자열 정규화."""

    if not isinstance(value, str):
        return ""

    return re.sub(
        r"[\W_]+",
        "",
        value.casefold()
    )


def get_product_match(document, ad=None):
    """근거자료의 제품명 및 브랜드 일치 여부를 확인합니다."""

    ad = ad or {}

    product_name = normalize_for_matching(
        ad.get("productName")
    )

    brand_name = normalize_for_matching(
        ad.get("brandName")
    )

    document_text = normalize_for_matching(
    " ".join(
        str(document.get(field) or "")
        for field in (
            "title",
            "publisher"
        )
    )
)

    product_match = bool(
        len(product_name) >= 4
        and product_name in document_text
    )

    brand_match = bool(
        len(brand_name) >= 2
        and brand_name in document_text
    )

    return product_match, brand_match


def rerank_evidence(documents, ad=None, top_k=5):
    """유사도와 제품 일치도를 기반으로 근거자료를 재정렬합니다."""

    ad = ad or {}
    ranked = []

    for document in documents:

        item = dict(document)

        similarity = float(
            item.get("similarity", 0)
        )

        product_match, brand_match = get_product_match(
            item,
            ad
        )

        score = similarity

        if product_match:
            score += 0.15

        if brand_match:
            score += 0.05

        item["productMatch"] = product_match
        item["brandMatch"] = brand_match
        item["rankingScore"] = round(score, 4)

        ranked.append(item)

    ranked.sort(
        key=lambda item: item["rankingScore"],
        reverse=True
    )

    # 중복 ID 및 URL 제거
    results = []
    seen_ids = set()
    seen_urls = set()

    for item in ranked:

        document_id = item["id"]
        url = item.get("url")

        if document_id in seen_ids:
            continue

        if url and url in seen_urls:
            continue

        seen_ids.add(document_id)

        if url:
            seen_urls.add(url)

        results.append(item)

        if len(results) >= top_k:
            break

    return results

if __name__ == "__main__":

    print("===== PROOFLENS pgvector 검색 테스트 =====")

    query = input("\n검증할 광고 주장을 입력하세요: ")

    results = search_evidence(query, top_k=3)

    print("\n===== 근거자료 검색 결과 =====")

    if not results:
        print("관련 근거자료가 없습니다.")

    for rank, result in enumerate(results, start=1):

        print(f"\n순위: {rank}")
        print(f"ID: {result['id']}")
        print(f"제목: {result['title']}")
        print(f"기관: {result['publisher']}")
        print(f"유사도: {result['similarity']:.4f}")
        print(f"내용: {result['content']}")
        print(f"출처: {result['url']}")
