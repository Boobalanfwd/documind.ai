import pytest

from documind.application.embeddings import cosine_similarity, dot_product, euclidean_distance


def test_vector_math():
    assert cosine_similarity([1, 0], [0.8, 0.2]) == pytest.approx(0.9701425)
    assert cosine_similarity([1, 0], [0, 1]) == pytest.approx(0)
    assert dot_product([1, 2], [3, 4]) == 11
    assert euclidean_distance([1, 2], [4, 6]) == 5


@pytest.mark.parametrize("left,right", [([1], [1, 2]), ([], [])])
def test_cosine_rejects_invalid_vectors(left, right):
    with pytest.raises(ValueError):
        cosine_similarity(left, right)


def test_cosine_rejects_zero_vector():
    with pytest.raises(ValueError, match="zero vector"):
        cosine_similarity([0, 0], [1, 1])
