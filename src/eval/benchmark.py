"""
PR Review Agent 评测基准。
在已知缺陷的测试用例上运行审查 Agent，
计算精确率、召回率和 F1 分数。
"""
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.eval.test_cases import TestCase, ExpectedFinding, TEST_CASES
from src.orchestration.review_graph import PRReviewOrchestrator
from src.models.findings import ReviewReport


@dataclass
class EvalResult:
    """单个测试用例的评测结果。"""
    test_case: TestCase
    report: ReviewReport | None = None
    true_positives: int = 0       # 找到了真实缺陷
    false_positives: int = 0      # 报告了不存在的缺陷
    false_negatives: int = 0      # 遗漏了真实缺陷
    precision: float = 0.0        # 精确率
    recall: float = 0.0           # 召回率
    f1_score: float = 0.0         # F1 分数
    duration_seconds: float = 0.0
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "test": self.test_case.name,
            "precision": round(self.precision, 3),
            "recall": round(self.recall, 3),
            "f1": round(self.f1_score, 3),
            "tp": self.true_positives,
            "fp": self.false_positives,
            "fn": self.false_negatives,
            "duration_s": round(self.duration_seconds, 1),
            "error": self.error,
        }


@dataclass
class BenchmarkReport:
    """所有测试用例的汇总结果。"""
    results: list[EvalResult] = field(default_factory=list)

    @property
    def avg_precision(self) -> float:
        """平均精确率。"""
        vals = [r.precision for r in self.results if r.error is None]
        return sum(vals) / len(vals) if vals else 0.0

    @property
    def avg_recall(self) -> float:
        """平均召回率。"""
        vals = [r.recall for r in self.results if r.error is None]
        return sum(vals) / len(vals) if vals else 0.0

    @property
    def avg_f1(self) -> float:
        """平均 F1 分数。"""
        vals = [r.f1_score for r in self.results if r.error is None]
        return sum(vals) / len(vals) if vals else 0.0

    @property
    def total_duration(self) -> float:
        """总耗时（秒）。"""
        return sum(r.duration_seconds for r in self.results)

    @property
    def passed(self) -> int:
        """通过的测试数。"""
        return sum(1 for r in self.results if r.error is None)

    @property
    def failed(self) -> int:
        """失败的测试数。"""
        return sum(1 for r in self.results if r.error is not None)

    def summary(self) -> str:
        """格式化的评测报告。"""
        lines = [
            "=" * 60,
            "           PR Review Agent — 评测结果",
            "=" * 60,
            f"  测试用例：{len(self.results)}（{self.passed} 通过，{self.failed} 失败）",
            f"  精确率：  {self.avg_precision:.1%}",
            f"  召回率：  {self.avg_recall:.1%}",
            f"  F1 分数： {self.avg_f1:.1%}",
            f"  总耗时：  {self.total_duration:.0f}s",
            "=" * 60,
        ]
        for r in self.results:
            status = "✅" if r.error is None else "❌"
            lines.append(
                f"  {status} {r.test_case.name:40s} "
                f"P={r.precision:.2f} R={r.recall:.2f} F1={r.f1_score:.2f}"
                + (f"  ({r.error})" if r.error else "")
            )
        return "\n".join(lines)


class Benchmark:
    """
    在已知测试用例上运行 PR Review Agent 并评测准确度。

    评测方法：
    - 真阳（TP）：Agent 发现了 expected_findings 中存在的缺陷
    - 假阳（FP）：Agent 报告了 should_not_find 中的内容
    - 假阴（FN）：Agent 遗漏了 expected_findings 中的缺陷

    匹配通过发现标题与期望关键词的关键词重叠来实现。
    """

    def __init__(self, model: str | None = None):
        self.orchestrator = PRReviewOrchestrator(model=model)

    def run(self, test_cases: list[TestCase] | None = None) -> BenchmarkReport:
        """运行完整评测套件。"""
        cases = test_cases or TEST_CASES
        results: list[EvalResult] = []

        for tc in cases:
            print(f"\n{'='*60}")
            print(f"运行：{tc.name}")
            print(f"  描述：{tc.description}")
            result = self._evaluate_one(tc)
            results.append(result)
            print(f"  P={result.precision:.2f} R={result.recall:.2f} F1={result.f1_score:.2f}")

        return BenchmarkReport(results=results)

    def _evaluate_one(self, tc: TestCase) -> EvalResult:
        """运行单个测试用例并计算指标。"""
        result = EvalResult(test_case=tc)

        try:
            t0 = time.time()
            report = self.orchestrator.review(
                repo_path=tc.repo_path,
                source_ref=tc.source_ref,
                target_ref=tc.target_ref,
            )
            result.duration_seconds = time.time() - t0
            result.report = report

            # 将发现与期望缺陷进行匹配
            finding_titles = [f.title.lower() for f in report.findings]

            tp = 0
            for expected in tc.expected_findings:
                # 如果所有关键词都出现在某条发现的标题中，视为匹配
                matched = any(
                    all(kw.lower() in title for kw in expected.title_keywords)
                    for title in finding_titles
                )
                if matched:
                    tp += 1
                else:
                    result.false_negatives += 1

            # 假阳 = 报告的发现中包含 should_not_find 关键词
            fp = 0
            for title in finding_titles:
                if any(kw.lower() in title for kw in tc.should_not_find):
                    fp += 1
            # 超出预期的发现也计入潜在假阳
            extra = max(0, len(report.findings) - tp - fp)
            fp += extra

            result.true_positives = tp
            result.false_positives = fp

            # 计算指标
            total_positives = tp + fp
            total_expected = len(tc.expected_findings)

            result.precision = tp / total_positives if total_positives > 0 else 0.0
            result.recall = tp / total_expected if total_expected > 0 else 1.0
            result.f1_score = (
                2 * result.precision * result.recall / (result.precision + result.recall)
                if (result.precision + result.recall) > 0
                else 0.0
            )

        except Exception as e:
            result.error = str(e)

        return result

    def save_results(self, report: BenchmarkReport, path: Path | None = None) -> Path:
        """将评测结果保存为 JSON。"""
        path = path or Path("data/benchmark_results.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "avg_precision": report.avg_precision,
            "avg_recall": report.avg_recall,
            "avg_f1": report.avg_f1,
            "total_duration_s": report.total_duration,
            "results": [r.to_dict() for r in report.results],
        }
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        return path


# CLI 入口
if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent.parent))

    benchmark = Benchmark()
    report = benchmark.run()
    print(report.summary())
    saved = benchmark.save_results(report)
    print(f"\n结果已保存至：{saved}")
