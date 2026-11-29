import pytest

import stat_eval as S


def test_bootstrap_ci_of_constant_is_degenerate():
    ci = S.bootstrap_ci([1.0] * 20)
    assert ci['mean'] == 1.0
    assert ci['lo'] == 1.0 and ci['hi'] == 1.0
    assert ci['n'] == 20


def test_bootstrap_ci_signs_and_determinism():
    negative = S.bootstrap_ci([-0.01] * 40)
    assert negative['hi'] < 0
    positive = S.bootstrap_ci([0.01] * 40)
    assert positive['lo'] > 0
    mixed = S.bootstrap_ci([-0.02, 0.02] * 20)
    assert mixed['lo'] < 0 < mixed['hi']
    assert mixed == S.bootstrap_ci([-0.02, 0.02] * 20)


def test_fold_verdict_needs_four_of_five():
    assert S.fold_verdict([[-0.1], [-0.1], [-0.1], [-0.1], [0.1]])['passed'] is True
    assert S.fold_verdict([[-0.1], [-0.1], [-0.1], [0.1], [0.1]])['passed'] is False


def test_bucket_sample_check_races_or_runners():
    result = S.bucket_sample_check({
        'by_races': {'races': 30, 'runners': 50},
        'by_runners': {'races': 5, 'runners': 300},
        'too_small': {'races': 5, 'runners': 50},
    })
    assert result['passed'] is False
    assert result['failed'] == ['too_small']
    assert result['buckets']['by_runners']['ok'] is True


def test_evaluate_variant_pass_and_fail_paths():
    good = S.evaluate_variant([[-0.01] * 40] * 5,
                              buckets={'all': {'races': 40, 'runners': 480}})
    assert good['passed'] is True
    assert good['reasons'] == []

    weak_folds = S.evaluate_variant(
        [[-0.01] * 40, [-0.01] * 40, [-0.01] * 40, [0.01] * 40, [0.01] * 40],
        buckets={'all': {'races': 40, 'runners': 480}})
    assert weak_folds['passed'] is False
    assert any('改善 fold' in reason for reason in weak_folds['reasons'])

    small_bucket = S.evaluate_variant(
        [[-0.01] * 40] * 5,
        buckets={'tiny': {'races': 3, 'runners': 20}})
    assert small_bucket['passed'] is False
    assert any('分桶' in reason for reason in small_bucket['reasons'])

    not_enough_folds = S.evaluate_variant([[-0.01] * 40] * 3)
    assert not_enough_folds['passed'] is False
    assert any('fold 數不足' in reason for reason in not_enough_folds['reasons'])


def test_bootstrap_ci_rejects_empty_and_handles_single_sample():
    with pytest.raises(ValueError):
        S.bootstrap_ci([])
    single = S.bootstrap_ci([-0.5])
    assert single['mean'] == -0.5
    assert single['lo'] == single['hi'] == -0.5
    assert single['n'] == 1
    assert single['n_boot'] == S.DEFAULT_BOOTSTRAP


def test_bootstrap_ci_default_seed_is_reproducible():
    values = [-0.9, 0.2, -0.1, 0.4, -0.3, 0.05, -0.02, 0.11]
    assert S.bootstrap_ci(values) == S.bootstrap_ci(values)
    assert S.DEFAULT_SEED == 42


def test_fold_verdict_ignores_empty_folds_and_boundaries():
    empty = S.fold_verdict([])
    assert empty['total'] == 0 and empty['passed'] is False
    padded = S.fold_verdict([[-0.1], [-0.1], [-0.1], [-0.1], []])
    assert padded['total'] == 4
    assert padded['improved'] == 4
    assert padded['passed'] is True  # fold_verdict 只計改善數；fold 數門檻由 evaluate_variant 負責
    exactly_four = S.fold_verdict([[-0.1], [-0.1], [-0.1], [-0.1], [0.1]])
    assert exactly_four['improved'] == 4 and exactly_four['passed'] is True
    three_of_five = S.fold_verdict([[-0.1], [-0.1], [-0.1], [0.1], [0.1]])
    assert three_of_five['passed'] is False


def test_evaluate_variant_empty_fold_does_not_count_towards_five():
    padded = S.evaluate_variant([[-0.01] * 10] * 4 + [[]])
    assert padded['folds']['total'] == 4
    assert padded['passed'] is False
    assert any('fold 數不足' in reason for reason in padded['reasons'])


def test_evaluate_variant_ci_gate_can_fail_while_all_folds_improve():
    # Every fold mean is slightly negative, but within-fold variance is huge,
    # so the 95% CI of the flat mean still includes zero.
    folds = [[-10.0, 9.9] * 20] * 5
    result = S.evaluate_variant(folds, n_boot=500)
    assert result['folds']['improved'] == 5
    assert result['ci']['hi'] >= 0
    assert result['passed'] is False
    assert any('CI 未全負' in reason for reason in result['reasons'])


def test_evaluate_variant_zero_delta_is_not_accepted():
    result = S.evaluate_variant([[0.0] * 20] * 5, n_boot=200)
    assert result['passed'] is False
    assert any('CI 未全負' in reason for reason in result['reasons'])


def test_bucket_sample_check_boundaries_and_missing_keys():
    result = S.bucket_sample_check({
        'races_30': {'races': 30, 'runners': 0},
        'races_29_runners_299': {'races': 29, 'runners': 299},
        'races_29_runners_300': {'races': 29, 'runners': 300},
        'empty': {},
    })
    assert result['buckets']['races_30']['ok'] is True
    assert result['buckets']['races_29_runners_299']['ok'] is False
    assert result['buckets']['races_29_runners_300']['ok'] is True
    assert result['buckets']['empty']['ok'] is False
    assert result['failed'] == ['races_29_runners_299', 'empty']
    assert result['passed'] is False


def test_evaluate_variant_without_buckets_reports_none():
    result = S.evaluate_variant([[-0.01] * 20] * 5)
    assert result['buckets'] is None
    assert result['passed'] is True
    empty = S.evaluate_variant([[-0.01] * 20] * 5, buckets={})
    assert empty['buckets'] is None
    assert empty['passed'] is True


def test_evaluate_variant_lists_all_failure_reasons():
    result = S.evaluate_variant([[0.01] * 20] * 3,
                                buckets={'tiny': {'races': 5, 'runners': 10}},
                                n_boot=200)
    assert result['passed'] is False
    joined = ' | '.join(result['reasons'])
    assert 'CI 未全負' in joined
    assert 'fold 數不足' in joined
    assert '改善 fold' in joined
    assert '分桶' in joined
