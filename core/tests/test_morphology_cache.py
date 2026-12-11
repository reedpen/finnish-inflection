"""UralicNlpAdapter's caches stay bounded in a long-running process."""

from finnish_core.morphology import BoundedCache, UralicNlpAdapter


def test_bounded_cache_forgets_the_least_recently_used():
    cache = BoundedCache(2)
    cache.put("a", 1)
    cache.put("b", 2)
    assert cache.get("a") == 1  # now "b" is the oldest
    cache.put("c", 3)

    assert len(cache) == 2
    assert cache.get("b") is None and cache.get("a") == 1 and cache.get("c") == 3


class FakeHfst:
    """Like pyhfst.Hfst: memoizes every string looked up while ``cache`` is on."""

    def __init__(self):
        self.cache = True
        self.mem = {}

    def lookup(self, string):
        if self.cache:
            self.mem[string] = [(string, 0.0)]
        return [[string, 0.0]]


class FakeUralicApi:
    """uralicNLP's module API: transducer caches, analyze and generate."""

    def __init__(self):
        self.analyzer = FakeHfst()
        self.generator = FakeHfst()
        self.analyzer_cache = {"analyser": self.analyzer}
        self.generator_cache = {"generator": [self.generator]}
        self.calls = 0

    def analyze(self, word, language):
        self.calls += 1
        return [tuple(item) for item in self.analyzer.lookup(word)]

    def generate(self, query, language):
        self.calls += 1
        return [tuple(item) for item in self.generator.lookup(query)]


def test_adapter_caches_stay_bounded_and_transducer_memos_stay_empty():
    api = FakeUralicApi()
    adapter = UralicNlpAdapter(api, cache_size=50)

    for n in range(500):
        assert adapter.analyze(f"sana{n}", "fin") == [(f"sana{n}", 0.0)]
        assert adapter.generate(f"sana{n}+N+Sg+Gen", "fin")

    assert len(adapter._analyses) == 50 and len(adapter._generated) == 50
    assert api.analyzer.mem == {} and api.analyzer.cache is False
    assert api.generator.mem == {} and api.generator.cache is False


def test_adapter_answers_repeated_lookups_from_its_cache():
    api = FakeUralicApi()
    adapter = UralicNlpAdapter(api)

    first = adapter.analyze("talo", "fin")
    first.append(("mutated", 1.0))  # callers get their own list
    calls = api.calls

    assert adapter.analyze("talo", "fin") == [("talo", 0.0)]
    assert api.calls == calls
