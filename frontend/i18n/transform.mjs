// @ts-nocheck: walks parser output, whose types don't fit a generic walker.
/**
 * Finds the texts people see in the app's source and wraps them for translation, at build
 * time. The source stays plain English; this one file decides what counts as a text, and
 * both the build (vite plugin, svelte preprocessor) and the list for translators
 * (extract.mjs) use it, so the two can't disagree.
 *
 *   <p>Read <a href="…">the guide</a> first.</p>   one message: "Read <0>the guide</0> first."
 *   {n} book{n === 1 ? '' : 's'}                   a plural: "{0} book" / "{0} books"
 *   { label: 'Title' }, busy ? 'Saving…' : 'Save'  messages of their own
 *
 * What it takes for a text but isn't one goes in ignore.json.
 */
import { readFileSync } from 'node:fs';
import { parse } from 'svelte/compiler';
import MagicString from 'magic-string';

const ignored = new Set(JSON.parse(readFileSync(new URL('./ignore.json', import.meta.url), 'utf8')));

/** Files whose strings are data or drawing code, not interface text. */
export const SKIP_FILES = /(\.test\.|\.d\.ts$|\/lib\/i18n\/|\/lib\/wiki\/|\/lib\/shelf-icons\/|\/search\/(index-plugin|extract)\.ts$)/;

/** Attributes and component props that hold a text. */
const TEXT_ATTR = /^(title|label|placeholder|description|alt|aria-label|aria-description|aria-valuetext|aria-roledescription|empty|hint|help|heading|note|text|eyebrow|message|summary|caption|unit|noun|off|on|warning|suffix|prefix|intro|lead|name|question|data-tip|\w+(Label|Title|Text|Hint|Help|Note|Placeholder|Message|Description))$/;
const NOT_TEXT_ATTR = /^(class|style|href|src|srcset|id|for|type|name|value|role|rel|target|key|d|fill|stroke|transform|autocomplete|inputmode|pattern|accept|method|action|icon|kind|variant|tone|dir|points|viewBox|sizes|enterkeyhint|data-(?!tip$).*|aria-(controls|labelledby|describedby|current|live|haspopup|sort|autocomplete|activedescendant|orientation|relevant))$/;
/** Elements that sit inside a sentence. */
const INLINE = new Set(['a', 'b', 'strong', 'em', 'i', 'code', 'kbd', 'span', 'small', 'mark', 'abbr', 'time', 'u', 's', 'sub', 'sup', 'q', 'cite', 'wbr', 'br']);
/** Elements whose content is never translated. */
const VERBATIM = new Set(['code', 'kbd', 'pre', 'script', 'style', 'svg', 'textarea']);
/** Calls whose string arguments are names, not texts. */
const NAME_CALL = /^(includes|has|get|set|delete|append|add|startsWith|endsWith|indexOf|lastIndexOf|split|join|replace|replaceAll|match|matchAll|test|querySelector|querySelectorAll|closest|matches|getElementById|createElement|createElementNS|addEventListener|removeEventListener|dispatchEvent|CustomEvent|Event|KeyboardEvent|getItem|setItem|removeItem|matchMedia|getContext|getPropertyValue|setProperty|setAttribute|getAttribute|toggleAttribute|removeAttribute|hasAttribute|RegExp|fetch|import|log|warn|error|debug|info|localeCompare|toLocaleString|toLocaleDateString|toLocaleTimeString|DateTimeFormat|NumberFormat|RelativeTimeFormat|PluralRules|DisplayNames|Collator|URL|URLSearchParams|depends|invalidate|sortFrom|request|hasOwn|setRequestHeader|FontFace|load|observe|getEntriesByType|execCommand|supports|encodeURIComponent|decodeURIComponent|post|put|patch|del)$/;

const letters = /\p{L}{2,}/u;
const collapse = (s) => s.replace(/\s+/g, ' ');

/** Whether a string in code reads as a text: words, not a key, path, class list or format. */
export function readsAsText(s, loose = false) {
	const t = s.trim();
	if (!letters.test(t) || ignored.has(collapse(t))) return false;
	if (/^(https?:|mailto:|data:|blob:|\/|\.\/|\.\.\/|#|\$|@|--|M\d|m\d)/.test(t)) return false;
	if (/^[\w.-]+\/[\w.*+-]+$/.test(t) || /^[a-z]+([A-Z][a-z0-9]*)+$/.test(t)) return false; // mime type, camelCase
	if (/^[A-Z0-9_.+-]+$/.test(t)) return false; // EPUB, ISO_639
	if (/[\][]|\bvar\(|\bcalc\(|\w+-\w+:|^\w+\(.*\)$|(^| )(ns-|btn-|text-|bg-|border-|max-|min-|sm:|md:|lg:|hover:)/.test(t)) return false;
	if (/^[A-Z][a-z]+(-[a-z]+)+$/.test(t)) return true; // Sign-in
	if (/^[\w-]+(\.\w+)+$/.test(t) || /^[a-z0-9]+([-_:][a-z0-9]+)+$/i.test(t)) return false; // file.ext, kebab-case
	if (/^\S+$/.test(t)) return /^[\p{Lu}“"‘(]/u.test(t) || /…$/.test(t) || (loose && /^\p{Ll}+[.,:]?$/u.test(t));
	return /\p{Ll}/u.test(t);
}

const callee = (n) => (n.type === 'Identifier' ? n.name : n.type === 'MemberExpression' && !n.computed ? n.property.name : '');
const isStr = (n) => n?.type === 'Literal' && typeof n.value === 'string';

/** `n === 1 ? 'a' : 'b'` as {n, one, many} (node n and the two literal texts), else null. */
function pluralChoice(node) {
	if (node?.type !== 'ConditionalExpression' || node.test.type !== 'BinaryExpression') return null;
	const { left, operator, right } = node.test;
	if (right.type !== 'Literal' || right.value !== 1) return null;
	const a = literalText(node.consequent);
	const b = literalText(node.alternate);
	if (a === null || b === null) return null;
	if (operator === '===' || operator === '==') return { n: left, one: a, many: b };
	if (operator === '!==' || operator === '!=' || operator === '>') return { n: left, one: b, many: a };
	return null;
}
const literalText = (n) =>
	isStr(n) ? n.value : n?.type === 'TemplateLiteral' && !n.expressions.length ? n.quasis[0].value.cooked : null;

/** The expression without TypeScript and parentheses wrappers. */
const bare = (n) => (n && /^(TS(As|Satisfies|NonNull)Expression|ParenthesizedExpression)$/.test(n.type) ? bare(n.expression) : n);

class Transformer {
	constructor(code, file) {
		this.code = code;
		this.file = file;
		this.s = new MagicString(code);
		this.found = [];
		this.used = new Set();
	}
	src(node) {
		return this.code.slice(node.start, node.end);
	}
	/** Source of a node with the texts inside it wrapped. */
	done(node) {
		return this.s.slice(node.start, node.end);
	}
	add(id, many, at) {
		this.found.push({ id, many, file: this.file, line: this.code.slice(0, at).split('\n').length });
	}

	/**
	 * Joins texts and expressions into one message. items: {text} | {expr} | {raw, args...}.
	 * Returns {one, many, n, args} with the numbered placeholders; many only for a plural.
	 */
	compose(items) {
		let one = '';
		let many = '';
		let n = null;
		const args = [];
		for (const it of items) {
			if ('text' in it) {
				one += it.text;
				many += it.text;
				continue;
			}
			const node = bare(it.expr);
			const choice = pluralChoice(node);
			if (choice && (n === null || n === this.src(choice.n))) {
				n = this.src(choice.n);
				one += choice.one;
				many += choice.many;
				continue;
			}
			const src = this.done(it.expr);
			let i = args.indexOf(src);
			if (i < 0) i = args.push(src) - 1;
			one += `{${i}}`;
			many += `{${i}}`;
		}
		return { one, many: n === null ? null : many, n, args };
	}

	/** Wraps the texts inside a message's expressions, but not the word endings that
	 * become part of the message itself. */
	parts(exprs, ctx) {
		const n = exprs.map((e) => pluralChoice(bare(e))).find(Boolean)?.n;
		for (const e of exprs) {
			const choice = pluralChoice(bare(e));
			if (!choice || this.src(choice.n) !== this.src(n)) this.js(e, ctx);
		}
	}

	call({ one, many, n, args }, at) {
		const rest = args.map((a) => `, ${a}`).join('');
		this.add(one, many, at);
		if (n === null) {
			this.used.add('__t');
			return `__t(${JSON.stringify(one)}${rest})`;
		}
		this.used.add('__n');
		return `__n(${JSON.stringify(one)}, ${JSON.stringify(many)}, ${n}${rest})`;
	}

	/** Wraps texts in a JS expression or program. ctx.text: the value is shown to people. */
	js(node, ctx = {}) {
		if (!node || typeof node !== 'object') return;
		if (Array.isArray(node)) return node.forEach((x) => this.js(x, ctx));
		if (!node.type) return;
		if (/^TS(?!As|Satisfies|NonNull)/.test(node.type)) return;
		switch (node.type) {
			case 'ImportDeclaration':
			case 'ExportAllDeclaration':
			case 'ImportExpression':
				return;
			case 'ExportNamedDeclaration':
				return this.js(node.declaration, ctx);
			case 'Literal': {
				if (typeof node.value !== 'string' || ctx.name || !readsAsText(node.value, ctx.text)) return;
				const [, pre, body, post] = node.value.match(/^(\s*)([^]*?)(\s*)$/);
				const call = this.call({ one: body, many: null, n: null, args: [] }, node.start);
				const q = (x) => JSON.stringify(x);
				this.s.overwrite(node.start, node.end, pre || post ? `(${pre ? q(pre) + ' + ' : ''}${call}${post ? ' + ' + q(post) : ''})` : call);
				return;
			}
			case 'TemplateLiteral': {
				const css = node.quasis.some((q) => /[{};=]|\b(px|rem|deg)\b/.test(q.value.cooked));
				this.parts(node.expressions, css ? {} : { text: true });
				const words = node.quasis.map((q) => q.value.cooked).join('\u0000');
				const plural = node.expressions.some((e) => pluralChoice(bare(e)));
				const plain = words.replace(/\u0000/g, ' ');
				const shown = plural || (letters.test(plain) && / /.test(words.trim()) && readsAsText(plain.trim(), ctx.text) && !/[{}=]|(^|;)\s*[a-z-]+:[^;]*;|^\s*[a-z-]+:\s*\S*\s*$|;$|px\b|^\s*\w+=/.test(plain));
				if (!shown || ctx.name) return;
				const items = [];
				node.quasis.forEach((q, i) => {
					items.push({ text: q.value.cooked });
					if (node.expressions[i]) items.push({ expr: node.expressions[i] });
				});
				const msg = this.compose(items);
				if (!letters.test(msg.one.replace(/\{\d+\}/g, '')) || ignored.has(msg.one.trim())) return;
				const [, pre, , post] = msg.one.match(/^(\s*)([^]*?)(\s*)$/);
				if (pre || post) {
					msg.one = msg.one.trim();
					if (msg.many) msg.many = msg.many.trim();
				}
				const call = this.call(msg, node.start);
				this.s.overwrite(node.start, node.end, pre || post ? `(${JSON.stringify(pre)} + ${call} + ${JSON.stringify(post)})` : call);
				return;
			}
			case 'TaggedTemplateExpression':
				return node.quasi.expressions.forEach((e) => this.js(e));
			case 'BinaryExpression':
				if (/^(={2,3}|!={1,2}|in|instanceof|[<>]=?)$/.test(node.operator)) {
					for (const side of [node.left, node.right]) if (!isStr(side)) this.js(side);
					return;
				}
				this.js(node.left, ctx);
				return this.js(node.right, ctx);
			case 'SwitchCase':
				return this.js(node.consequent, {});
			case 'MemberExpression':
				this.js(node.object, {});
				if (node.computed && !isStr(node.property)) this.js(node.property, {});
				return;
			case 'Property':
				if (node.computed && !isStr(node.key)) this.js(node.key, {});
				if (node.key.name === 'name' && isStr(node.value) && / /.test(node.value.value)) return this.js(node.value, {});
				if (/^(id|key|value|icon|type|kind|href|name|format|class|className|field|method|mode|code|path|url|sort|order|color|d|font|numeric|sensitivity|dateStyle|timeStyle|month|day|year|hour|minute|weekday|style|behavior|block|cache|credentials)$/.test(node.key.name ?? node.key.value)) {
					if (isStr(node.value) || node.value.type === 'TemplateLiteral') return this.js(node.value, { name: true, skip: true });
				}
				return this.js(node.value, { text: /^(label|title|text|hint|help|description|message|noun|one|many|unit|note|short|long|singular|plural)$/.test(node.key.name) });
			case 'PropertyDefinition':
				return this.js(node.value, {});
			case 'VariableDeclarator':
				// let { question = 'Are you sure?' } = $props();
				if (node.id.type === 'ObjectPattern') node.id.properties.forEach((p) => p.value?.type === 'AssignmentPattern' && this.js(p.value.right, {}));
				return this.js(node.init, {});
			case 'ConditionalExpression': {
				this.js(node.test, {});
				const choice = pluralChoice(node);
				if (choice && ctx.text && letters.test(choice.one) && letters.test(choice.many) && choice.one.trim() && !ctx.inMessage) {
					this.s.overwrite(node.start, node.end, this.call({ one: choice.one, many: choice.many, n: this.src(choice.n), args: [] }, node.start));
					return;
				}
				this.js(node.consequent, ctx);
				return this.js(node.alternate, ctx);
			}
			case 'LogicalExpression':
				this.js(node.left, ctx);
				return this.js(node.right, ctx);
			case 'NewExpression':
			case 'CallExpression': {
				const name = callee(node.callee);
				this.js(node.callee, {});
				if ((name === 'plural' || name === 'count') && isStr(node.arguments[1])) {
					// plural(n, 'book'): i18n/index.ts looks up "{0} book".
					const one = node.arguments[1].value;
					const many = isStr(node.arguments[2]) ? node.arguments[2].value : `${one}s`;
					this.add(`{0} ${one}`, `{0} ${many}`, node.start);
					return this.js(node.arguments[0], {});
				}
				for (const a of node.arguments) {
					if (NAME_CALL.test(name) && (isStr(a) || a.type === 'TemplateLiteral' || a.type === 'ArrayExpression')) continue;
					this.js(a, {});
				}
				return;
			}
			default:
				for (const k in node) if (!/^(type|start|end|loc|parent|metadata|typeAnnotation|returnType|typeParameters|typeArguments|leadingComments|trailingComments|comments|raw|regex)$/.test(k)) this.js(node[k], k === 'expression' || k === 'argument' ? ctx : {});
		}
	}

	attribute(attr) {
		if (attr.type !== 'Attribute') {
			// bind:, on:, class:, use:, spread...
			return this.js(attr.expression, {});
		}
		const { name, value } = attr;
		if (value === true) return;
		if (!Array.isArray(value)) return this.js(value.expression, { text: TEXT_ATTR.test(name) && !NOT_TEXT_ATTR.test(name), name: NOT_TEXT_ATTR.test(name) });
		const texts = value.filter((v) => v.type === 'Text');
		const exprs = value.filter((v) => v.type === 'ExpressionTag');
		if (NOT_TEXT_ATTR.test(name) || !TEXT_ATTR.test(name)) {
			if (NOT_TEXT_ATTR.test(name)) return exprs.forEach((e) => this.js(e.expression, { name: true }));
			// An unknown prop: only when it plainly reads as a sentence.
			if (exprs.length || !readsAsText(texts.map((t) => t.data).join(''))) return exprs.forEach((e) => this.js(e.expression, {}));
		}
		this.parts(exprs.map((e) => e.expression), { text: true });
		const items = value.map((v) => (v.type === 'Text' ? { text: v.data } : { expr: v.expression }));
		const only = texts.map((t) => t.data).join(' ').trim();
		if (!value.length || (!letters.test(only) && !exprs.some((e) => pluralChoice(bare(e.expression)))) || ignored.has(only) || (!exprs.length && !readsAsText(only, true))) return;
		const msg = this.compose(items);
		const start = attr.start;
		this.s.overwrite(start, attr.end, `${name}={${this.call(msg, start)}}`);
	}

	/** Does an element (or anything) hold text of its own a sentence could need? */
	inlineElement(n) {
		return n.type === 'RegularElement' && INLINE.has(n.name) && !n.attributes.some((a) => /^(animate|transition|in|out)/.test(a.type));
	}

	/** Children of an element or block: finds each sentence and wraps it whole. */
	fragment(nodes, verbatim = false) {
		if (!nodes) return;
		let run = [];
		const flush = () => {
			if (run.length) this.sentence(run, verbatim);
			run = [];
		};
		for (const n of nodes) {
			if (n.type === 'Text' || n.type === 'ExpressionTag' || this.inlineElement(n)) run.push(n);
			else if (n.type === 'Comment') continue;
			else if (/^(IfBlock|EachBlock|Component|RenderTag|HtmlTag|KeyBlock)$/.test(n.type)) run.push(n);
			else {
				flush();
				this.node(n, verbatim);
			}
		}
		flush();
	}

	sentence(run, verbatim) {
		const isText = (n) => n.type === 'Text' && letters.test(n.data);
		const pluralTag = (n) => n.type === 'ExpressionTag' && pluralChoice(bare(n.expression));
		const holdsText = (n) => n.type === 'RegularElement' && n.fragment.nodes.some((c) => isText(c) || c.type === 'ExpressionTag' || holdsText(c));
		// What stands before the first or after the last word belongs to the layout.
		const edge = (n) => (n.type === 'Text' ? !n.data.trim() : n.type !== 'ExpressionTag' && !holdsText(n)) || n.type === 'EachBlock' || n.type === 'IfBlock';
		let a = 0;
		let b = run.length;
		while (a < b && edge(run[a])) this.node(run[a++], verbatim);
		while (b > a && edge(run[b - 1])) this.node(run[--b], verbatim);
		run = run.slice(a, b);
		const ownText = run.some(isText) || run.some(pluralTag);
		if (verbatim || !ownText) return run.forEach((n) => this.node(n, verbatim));

		const args = [];
		const els = [];
		let one = '';
		let many = '';
		let n = null;
		const put = (t) => {
			one += t;
			many += t;
		};
		const walk = (nodes) => {
			for (const c of nodes) {
				if (c.type === 'Comment') continue;
				if (c.type === 'Text') put(collapse(c.data));
				else if (c.type === 'ExpressionTag') {
					const choice = pluralChoice(bare(c.expression));
					if (choice && (n === null || n === this.src(choice.n))) {
						n = this.src(choice.n);
						one += choice.one;
						many += choice.many;
						continue;
					}
					const str = literalText(c.expression);
					if (str !== null && !letters.test(str)) {
						put(str);
						continue;
					}
					this.js(c.expression, { text: true });
					const src = this.done(c.expression);
					let i = args.indexOf(src);
					if (i < 0) i = args.push(src) - 1;
					put(`{${i}}`);
				} else {
					const i = els.push('') - 1;
					const opens = this.inlineElement(c) && !VERBATIM.has(c.name) && holdsText(c) && c.fragment.nodes.every((k) => k.type === 'Text' || k.type === 'ExpressionTag' || k.type === 'Comment' || this.inlineElement(k));
					if (opens) {
						c.attributes.forEach((at) => this.attribute(at));
						const inner = c.fragment.nodes;
						put(`<${i}>`);
						walk(inner);
						put(`</${i}>`);
						const head = this.s.slice(c.start, inner[0].start);
						els[i] = `{#snippet e${i}(k)}${head}{@render k.draw(k.parts)}</${c.name}>{/snippet}`;
					} else {
						this.node(c, false);
						put(`<${i}/>`);
						els[i] = `{#snippet e${i}()}${this.done(c)}{/snippet}`;
					}
				}
			}
		};
		walk(run);
		const lead = one.match(/^\s*/)[0];
		const tail = one.match(/\s*$/)[0];
		one = one.trim();
		many = many.trim();
		const start = run[0].start;
		const end = run.at(-1).end;
		if (ignored.has(one) || !letters.test(one.replace(/\{\d+\}|<\/?\d+\/?>/g, ''))) return;
		const msg = { one, many: n === null ? null : many, n, args };
		let out;
		if (!els.length) out = `{${this.call(msg, start)}}`;
		else {
			this.add(one, msg.many, start);
			this.used.add('I18nText');
			out = `<I18nText m={${JSON.stringify(one)}}${n === null ? '' : ` many={${JSON.stringify(many)}} n={${n}}`}${args.length ? ` a={[${args.join(', ')}]}` : ''}>${els.join('')}</I18nText>`;
		}
		this.s.overwrite(start, end, lead + out + tail);
	}

	node(n, verbatim = false) {
		if (!n) return;
		switch (n.type) {
			case 'Text':
			case 'Comment':
				return;
			case 'ExpressionTag':
				return verbatim ? undefined : this.js(n.expression, { text: true });
			case 'HtmlTag':
				return this.js(n.expression, {});
			case 'RenderTag':
				return this.js(n.expression, {});
			case 'ConstTag':
				return this.js(n.declaration, {});
			case 'IfBlock':
				this.js(n.test, {});
				this.fragment(n.consequent.nodes, verbatim);
				return this.fragment(n.alternate?.nodes, verbatim);
			case 'EachBlock':
				this.js(n.expression, {});
				this.fragment(n.body.nodes, verbatim);
				return this.fragment(n.fallback?.nodes, verbatim);
			case 'KeyBlock':
				return this.fragment(n.fragment.nodes, verbatim);
			case 'AwaitBlock':
				for (const f of [n.pending, n.then, n.catch]) this.fragment(f?.nodes, verbatim);
				return;
			case 'SnippetBlock':
				return this.fragment(n.body.nodes, verbatim);
			default:
				n.attributes?.forEach((a) => this.attribute(a));
				if (n.type === 'RegularElement' && (VERBATIM.has(n.name))) return this.fragment(n.fragment?.nodes, true);
				return this.fragment(n.fragment?.nodes, verbatim);
		}
	}
}

const importLine = (used) => {
	const names = [...used].filter((n) => n !== 'I18nText');
	return (names.length ? `import { ${names.join(', ')} } from '$lib/i18n';` : '') + (used.has('I18nText') ? `import I18nText from '$lib/i18n/T.svelte';` : '');
};

/** {code, map, found}: the file with its texts wrapped, and the list of them. */
export function transformSvelte(code, file) {
	const ast = parse(code, { modern: true, filename: file });
	const t = new Transformer(code, file);
	if (ast.module) t.js(ast.module.content.body, {});
	if (ast.instance) t.js(ast.instance.content.body, {});
	t.fragment(ast.fragment.nodes);
	if (!t.used.size) return { code, map: null, found: t.found };
	const line = importLine(t.used);
	const script = ast.instance ?? ast.module;
	if (script) t.s.appendLeft(script.content.start, line);
	else t.s.prepend(`<script lang="ts">${line}</script>\n`);
	return { code: t.s.toString(), map: t.s.generateMap({ source: file, hires: true }), found: t.found };
}

export function transformScript(code, file) {
	// Svelte's parser reads TypeScript; a script is a component without markup.
	const open = '<script lang="ts">';
	const wrapped = `${open}${code.replaceAll('</script', '<\\script')}</script>`;
	const ast = parse(wrapped, { modern: true, filename: file });
	const t = new Transformer(wrapped, file);
	t.js(ast.instance.content.body, {});
	if (!t.used.size) return { code, map: null, found: t.found };
	t.s.prependRight(open.length, importLine(t.used));
	t.s.remove(0, open.length);
	t.s.remove(wrapped.length - '</script>'.length, wrapped.length);
	return { code: t.s.toString(), map: t.s.generateMap({ source: file, hires: true }), found: t.found };
}
