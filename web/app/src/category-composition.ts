export type CategoryDefinition = {
  id?: unknown;
  alias?: unknown;
  title_zh?: unknown;
  name?: unknown;
  composable?: unknown;
  is_composite?: unknown;
  parent_category_ids?: unknown;
};

export type CategoryCompositionOption = { value: string; label: string };

export function categoryCompositionOptions(
  categories: readonly CategoryDefinition[],
): CategoryCompositionOption[] {
  const seen = new Set<string>();
  const result: CategoryCompositionOption[] = [];
  for (const category of categories) {
    const value = String(category.id ?? "").trim();
    if (!value || category.composable === false || seen.has(value)) continue;
    seen.add(value);
    const label = String(category.alias || category.title_zh || category.name || value);
    result.push({ value, label });
  }
  return result;
}

export function hasCategoryComposition(
  categories: readonly CategoryDefinition[],
  categoryIds: readonly string[],
): boolean {
  if (categoryIds.length !== 2 || !categoryIds[0] || !categoryIds[1]
      || categoryIds[0] === categoryIds[1]) return false;
  const selected = [...categoryIds].sort();
  return categories.some(category => {
    if (category.is_composite !== true || !Array.isArray(category.parent_category_ids)) return false;
    const parents = category.parent_category_ids.map(value => String(value)).sort();
    return parents.length === 2 && parents[0] === selected[0] && parents[1] === selected[1];
  });
}

export function canCreateCategoryComposition(
  categories: readonly CategoryDefinition[],
  categoryIds: readonly string[],
): boolean {
  if (hasCategoryComposition(categories, categoryIds)) return false;
  const allowed = new Set(categoryCompositionOptions(categories).map(item => item.value));
  return categoryIds.length === 2
    && categoryIds[0] !== categoryIds[1]
    && categoryIds.every(value => allowed.has(value));
}
