import type { MagicShelfRule, MagicShelfRuleGroup } from '$api';
import { lineIconValue } from '$lib/shelf-icon';
import { newRule } from './rules';

// Ready-made magic shelves for the "What are magic shelves?" card: each one teaches a
// feature of the rules (dates, all, any, groups, yes/no fields) and can be loaded into the form.

export interface Recipe {
	name: string;
	icon: string;
	/** What the rules say, in words. */
	reads: string;
	/** The feature of the rules it shows off. */
	teaches: string;
	rules: () => MagicShelfRuleGroup;
}

function rule(field: string, operator: string, value: string | number | null): MagicShelfRule {
	return { ...newRule(field), operator, value };
}

export const RECIPES: Recipe[] = [
	{
		name: 'Fresh arrivals',
		icon: lineIconValue('sprout', 'sage'),
		reads: 'Date added within the last 30 days',
		teaches: 'A number on a date rule means days ago, so the shelf rolls forward by itself.',
		rules: () => ({ condition: 'AND', rules: [rule('timestamp', 'newer_than', '30')] })
	},
	{
		name: 'Unread favourites',
		icon: lineIconValue('star', 'brass'),
		reads: 'Rating at least 4 ★ and read status is Unread',
		teaches: 'Match all: every rule must hold.',
		rules: () => ({
			condition: 'AND',
			rules: [rule('rating', 'greater_or_equal', 8), rule('read_status', 'equal', 0)]
		})
	},
	{
		name: 'Speculative',
		icon: lineIconValue('rocket', 'sky'),
		reads: 'Tag contains fantasy, or science fiction, or sci-fi',
		teaches: 'Match any: one rule is enough. Text rules ignore case.',
		rules: () => ({
			condition: 'OR',
			rules: [rule('tag', 'contains', 'fantasy'), rule('tag', 'contains', 'science fiction'), rule('tag', 'contains', 'sci-fi')]
		})
	},
	{
		name: 'Next up in a series',
		icon: lineIconValue('layers', 'plum'),
		reads: 'Unread, and (in a series, or by an author you choose)',
		teaches: 'A group nests its own all/any inside the outer rules.',
		rules: () => ({
			condition: 'AND',
			rules: [
				rule('read_status', 'equal', 0),
				{ condition: 'OR', rules: [rule('series', 'is_not_empty', null), rule('author', 'contains', 'Pratchett')] }
			]
		})
	},
	{
		name: 'Needs a cover',
		icon: lineIconValue('book-dashed', 'rose'),
		reads: 'Has cover is No',
		teaches: 'Housekeeping shelves find gaps in your metadata.',
		rules: () => ({ condition: 'AND', rules: [rule('has_cover', 'equal', 0)] })
	}
];
