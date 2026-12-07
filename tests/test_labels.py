from collections import Counter

from kestrel.evals.labels import code_counts, load_labels


def test_load_labels_and_code_counts(tmp_path):
    p = tmp_path / "l.csv"
    p.write_text("case_id,verdict,codes,note\n"
                 "a,pass,,fine\n"
                 'b,fail,no-search;guessed,"asked for an order id, never searched"\n'
                 "c,fail,no-search,\n")
    labels = load_labels(p)
    assert [(l.case_id, l.verdict, l.codes) for l in labels] == [
        ("a", "pass", []), ("b", "fail", ["no-search", "guessed"]), ("c", "fail", ["no-search"])]
    assert labels[1].note == "asked for an order id, never searched"
    assert code_counts(labels) == Counter({"no-search": 2, "guessed": 1})
