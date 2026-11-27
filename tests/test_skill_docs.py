"""技能文档完整性测试：校验所有 Markdown 相对链接、标题锚点与违禁残留内容。"""

import re
import unicodedata
import unittest
from pathlib import Path


SKILL = Path(__file__).resolve().parents[1]


def slugify(heading: str) -> str:
    """按 GitHub Markdown 规则生成标题锚点。"""
    text = re.sub(r'`([^`]*)`', r'\1', heading.strip().lower())
    chars = []
    for ch in text:
        if ch in (' ', '-'):
            chars.append('-')
        elif unicodedata.category(ch)[0] in ('L', 'N') or ch == '_':
            chars.append(ch)
    return ''.join(chars)


def heading_slugs(path: Path) -> set[str]:
    slugs = set()
    in_fence = False
    for line in path.read_text(encoding='utf-8').splitlines():
        if line.lstrip().startswith('```'):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = re.match(r'^#{1,6}\s+(.+?)\s*$', line)
        if match:
            slugs.add(slugify(match.group(1)))
    return slugs


class SkillDocsTests(unittest.TestCase):
    def markdown_files(self):
        return [SKILL / 'SKILL.md', *sorted((SKILL / 'references').rglob('*.md'))]

    def test_all_relative_links_and_anchors_resolve(self):
        cache = {}
        for md in self.markdown_files():
            in_fence = False
            for line_no, line in enumerate(md.read_text(encoding='utf-8').splitlines(), 1):
                if line.lstrip().startswith('```'):
                    in_fence = not in_fence
                    continue
                if in_fence:
                    continue
                for match in re.finditer(r'\[[^\]]+\]\(([^)]+)\)', line):
                    target = match.group(1).strip()
                    if target.startswith(('http://', 'https://', 'mailto:')):
                        continue
                    path_part, _, anchor = target.partition('#')
                    resolved = md if not path_part else (md.parent / path_part).resolve()
                    self.assertTrue(resolved.exists(), f'{md}:{line_no} 链接文件不存在: {target}')
                    if anchor and resolved.suffix == '.md':
                        slugs = cache.setdefault(resolved, heading_slugs(resolved))
                        self.assertIn(anchor.lower(), slugs,
                                      f'{md}:{line_no} 锚点 #{anchor} 不存在于 {resolved.name}（可用: {sorted(slugs)}）')

    def test_no_stale_paths_or_session_specific_wording(self):
        forbidden = (
            'lyric-timing-review.md',
            'prompts-and-generation.md',
            'alignment-edit-qa.md',
            'shot-cinematography.md',
            'h3-singing-plan.md',
            'minimax-h3-prompt.md',
            'shared-audio-tools.md',
            '按照用户本次要求',
            '/Users/jiang',
            'Documents/workspace/llm_tests',
            'raw.githubusercontent.com/MiniMax-AI/MiniMax-H3/main',
        )
        for path in [*self.markdown_files(), SKILL / 'agents/openai.yaml']:
            content = path.read_text(encoding='utf-8')
            for item in forbidden:
                self.assertNotIn(item, content, f'{path.name} 仍含应清理内容: {item}')


if __name__ == '__main__':
    unittest.main()
