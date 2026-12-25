"""Per-invocation grants shared by the read-only and native design agents."""

import re
from contextlib import ExitStack
from dataclasses import dataclass

from .cli import Fault
from .native import session
from .providers import registry


def authorized_model(request):
    if request.get("consent") is not True:
        raise Fault("请先确认模型及本轮数据范围")
    profile = registry.current(resolve=False)[0]
    if request.get("active") != profile:
        raise Fault("模型已切换，请重新授权")
    return profile


def public_term(word):
    return (
        isinstance(word, str)
        and word == word.strip()
        and re.fullmatch(r"[\w .Ω%+()×*/-]{2,52}", word)
        and not re.search(
            r"(?i)(?:^[/.*]|//|\.\.|api[-_ ]?key|sk-[a-z0-9]{8}|bearer |[a-z0-9_-]{48})",
            word,
        )
    )


@dataclass(frozen=True)
class Grant:
    mode: str = "off"
    words: tuple[str, ...] = ()

    @classmethod
    def read(cls, request, *, required=False):
        mode = request.get("catalog", "off")
        words = request.get("public_keywords", [])
        if mode not in ("auto", "list", "off") or not isinstance(words, list):
            raise Fault("公开器件检索授权无效")
        if mode == "list":
            if not 1 <= len(words) <= 10 or not all(map(public_term, words)):
                raise Fault(
                    "请填写 1 至 10 个公开器件关键词，每个 2 至 52 字符，勿含路径或凭据"
                )
        elif words:
            raise Fault("指定关键词需选择限定检索")
        if required and mode == "off":
            raise Fault("原生方案需要联网复核器件，请先授权本次检索")
        return cls(mode, tuple(dict.fromkeys(words)))

    def describe(self):
        return {
            "off": "禁止联网检索",
            "list": "仅可按下列完整词检索，不展开系列。仅复核列出的或本轮库返回的商品编号",
            "auto": "可自主选择公开型号、系列、关键词和商品编号，不得发送工程和私人信息",
        }[self.mode]

    def preflight(self, cli, guard):
        """Avoid charging for a catalog-enabled turn without a working CLI."""
        if self.mode != "off":
            guard()
            cli.check_bridge()
            guard()


class Catalog(ExitStack):
    """Lazy, owned, empty CLI session. Never inherit an editor or a previous grant."""

    def __init__(self, cli, grant, guard, report):
        super().__init__()
        self.cli, self.grant, self.guard, self.report = cli, grant, guard, report
        self.editor = None
        self.returned = set()
        self.results = {}

    @property
    def automatic(self):
        return self.grant.mode == "auto"

    def _invoke(self, field, terms):
        self.guard()
        if self.grant.mode == "off":
            raise Fault("未授权公开器件检索")
        if not terms or len(terms) > 10 or not all(map(public_term, terms)):
            raise Fault("仅支持简短公开器件检索词")
        if not self.automatic and any(
            w not in self.grant.words and not (field == "codes" and w in self.returned)
            for w in terms
        ):
            raise Fault("超出本轮公开检索词范围，未联网。请改用授权词或向用户补证")
        if self.editor is None:
            self.editor = self.enter_context(session(self.cli))
        if self.editor.owned().get("path"):
            raise Fault("器件库后台会话意外绑定了工程，停止检索")
        self.report(
            ("核对编号" if field == "codes" else "检索公开器件")
            + " · "
            + "、".join(terms)
        )
        self.guard()
        results = self.editor.invoke("library", **{field: terms})
        self.guard()
        if not isinstance(results, list) or len(results) != len(terms):
            raise Fault("器件库返回不完整")
        return results

    def search(self, terms):
        if not terms or len(terms) > 10 or not all(map(public_term, terms)):
            raise Fault("仅支持简短公开器件检索词")
        self.guard()
        missing = [q for q in dict.fromkeys(terms) if q not in self.results]
        groups = self._invoke("queries", missing) if missing else []
        for group in groups:
            if not isinstance(group, list) or not all(
                isinstance(row, dict) for row in group
            ):
                raise Fault("器件候选格式无效")
            self.returned.update(
                row["code"]
                for row in group
                if re.fullmatch(r"C\d{2,10}", row.get("code") or "")
            )
        # Only reuse exact, positive matches during this grant. Never cache the
        # independent catalog verification or answers from a previous turn.
        fresh = dict(zip(missing, groups, strict=True))
        self.results.update({q: g for q, g in fresh.items() if g})
        return [self.results.get(q, []) for q in terms]

    def verify(self, codes):
        if not all(re.fullmatch(r"C\d{2,10}", code) for code in codes):
            raise Fault("商品编号无效")
        return self._invoke("codes", codes)
