"""Exclude selectors that require classes absent from the static homepage."""
import re
import tinycss2 as css
from lxml import html


def home_styles(markup, paths, site_css):
    classes = {name for group in html.fromstring(markup).xpath('//@class') for name in group.split()}
    # Interactive states and elements created by site.js after the initial render.
    classes.update('active is-active is-open show zh-original zh-expanded zh-back-top zh-footer zh-footer-inner zh-notice'.split())

    def possible(tokens):
        # Ignore nested tokens (notably :not() and attribute selectors).
        return all(b.value in classes for a,b in zip(tokens,tokens[1:])
                   if a.type=='literal' and a.value=='.' and b.type=='ident')

    def compact(rules):
        for rule in rules:
            if rule.type=='qualified-rule':
                groups=[[]]
                for token in rule.prelude:
                    if token.type=='literal' and token.value==',':
                        groups.append([])
                    else:
                        groups[-1].append(token)
                selectors=','.join(css.serialize(group) for group in groups if possible(group))
                if selectors:
                    yield selectors+'{'+css.serialize(rule.content)+'}'
            elif rule.type=='at-rule' and rule.lower_at_keyword in ('media','supports','layer') and rule.content is not None:
                body=''.join(compact(css.parse_rule_list(rule.content,skip_whitespace=True,skip_comments=True)))
                if body:
                    yield '@'+rule.at_keyword+css.serialize(rule.prelude)+'{'+body+'}'
            elif rule.type=='at-rule' and rule.lower_at_keyword!='charset':
                yield rule.serialize()
            elif rule.type=='comment' and rule.value.startswith('!'):
                yield rule.serialize()
            elif rule.type=='error':
                raise ValueError(rule.message)

    output=''.join(''.join(compact(css.parse_stylesheet(p.read_text(encoding='utf-8'),skip_whitespace=True))) for p in paths)
    output+=site_css.read_text(encoding='utf-8')
    # Inlined CSS resolves relative URLs from index.html rather than assets/.
    return re.sub(r"""url\((["']?)([\w.-]+)\1\)""",r'url("assets/\2")',output)
