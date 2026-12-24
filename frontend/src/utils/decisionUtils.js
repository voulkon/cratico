/**
 * Utility functions for processing decision data and entity relationships
 */

/**
 * Get the main recipient/sponsor entity from decision data
 * @param {Object} decision - The decision object
 * @param {Object|null} entityRelationships - The entity relationships data
 * @param {boolean} hasPreloadedEntityData - Whether entity data is preloaded
 * @returns {Object|null} The main recipient object or null
 */
export const getMainRecipient = (decision, entityRelationships, hasPreloadedEntityData) => {
  // If we have preloaded data from optimized API, use it
  if (hasPreloadedEntityData && decision.main_recipient) {
    return {
      entity: {
        afm: decision.main_recipient.afm,
        name: decision.main_recipient.name,
      },
      total_amount: decision.main_recipient.amount,
    };
  }

  // Otherwise use loaded entity relationships
  if (!entityRelationships?.relationships) return null;

  // First try to find sponsor or creditor with amount
  let recipient = entityRelationships.relationships.find(rel =>
    (rel.role?.toLowerCase().includes('sponsor') || rel.role?.toLowerCase().includes('creditor'))
    && rel.total_amount
  );

  // If no sponsor/creditor found, try to find ANY entity with an amount (excluding org which is usually 0)
  if (!recipient) {
    recipient = entityRelationships.relationships.find(rel =>
      rel.total_amount && rel.role?.toLowerCase() !== 'org'
    );
  }

  return recipient;
};

/**
 * Calculate the total amount to display for a decision
 * @param {Object} decision - The decision object
 * @param {Object|null} entityRelationships - The entity relationships data
 * @param {boolean} hasPreloadedEntityData - Whether entity data is preloaded
 * @param {Object|null} mainRecipient - The main recipient object (optional, will be calculated if not provided)
 * @returns {number|null} The display amount or null
 */
export const getTotalAmount = (decision, entityRelationships, hasPreloadedEntityData, mainRecipient = null) => {
  // The recorded amount is a non-monetary value (counterpart ΑΦΜ or a ΚΑΕ
  // budget code), not money.  The real amount is unknown, so never present
  // it as a monetary total.
  if (decision.has_invalid_amount) {
    return null;
  }

  // Corrected (verified) total always wins when the backend flags it —
  // the raw `amount` may be a data-entry typo (e.g. ×100/÷100 shift).
  if (decision.has_corrected_amounts && decision.corrected_amount != null) {
    return decision.corrected_amount;
  }

  // If we have preloaded entity amount, use it
  if (hasPreloadedEntityData && decision.entity_amount) {
    return decision.entity_amount;
  }

  // If main recipient provided and has amount, use it
  if (mainRecipient?.total_amount) {
    return mainRecipient.total_amount;
  }

  // Calculate main recipient if not provided
  if (!mainRecipient) {
    mainRecipient = getMainRecipient(decision, entityRelationships, hasPreloadedEntityData);
    if (mainRecipient?.total_amount) {
      return mainRecipient.total_amount;
    }
  }

  // Calculate total from all entities
  if (entityRelationships?.relationships) {
    const total = entityRelationships.relationships
      .filter(rel => rel.role?.toLowerCase() !== 'org') // Exclude org amounts
      .reduce((sum, rel) => {
        return sum + (rel.total_amount || 0);
      }, 0);
    if (total > 0) return total;
  }

  // Fall back to decision amount
  return decision.amount || null;
};

/**
 * Whether the hero should show the "amount is not a monetary value" warning
 * INSTEAD of an amount.
 *
 * A corrected amount takes precedence: it is a real monetary value, and the
 * flagged (ΑΦΜ/ΚΑΕ) field is merely one component excluded from it.  The
 * warning is then shown as an additional note rather than replacing the hero.
 *
 * @param {Object} decision - The decision object
 * @returns {boolean} True when the invalid-amount hero should replace the amount
 */
export const showInvalidAmountHero = (decision) =>
  !!decision?.has_invalid_amount &&
  !(decision?.has_corrected_amounts && decision?.corrected_amount != null);

/**
 * Resolve the amount to display in the detail hero.
 *
 * When a corrected (verified) amount exists it always wins — the raw `amount`
 * may be a data-entry typo (e.g. ×100/÷100 shift) or a non-monetary value.
 *
 * @param {Object} decision - The decision object
 * @returns {{ value: number|null, original: number|null, isCorrected: boolean }}
 */
export const getHeroAmount = (decision) => {
  const isCorrected = !!(
    decision?.has_corrected_amounts && decision?.corrected_amount != null
  );
  return {
    value: isCorrected ? decision.corrected_amount : (decision?.amount ?? null),
    original: decision?.amount ?? null,
    isCorrected,
  };
};

/**
 * Group entity relationships by role and AFM to eliminate duplicates
 * @param {Array} relationships - Array of relationship objects
 * @returns {Array} Processed relationships with occurrence counts
 */
export const groupEntityRelationships = (relationships) => {
  const groupedRelationships = {};

  relationships.forEach(rel => {
    const key = `${rel.role}-${rel.entity.afm}`;

    if (!groupedRelationships[key]) {
      groupedRelationships[key] = {
        ...rel,
        occurrences: 1,
        parent_key_paths: [rel.parent_key_path]
      };
    } else {
      groupedRelationships[key].occurrences += 1;
      groupedRelationships[key].parent_key_paths.push(rel.parent_key_path);
    }
  });

  return Object.values(groupedRelationships);
};

/**
 * Group entity relationships into counterpart rows:
 * excludes the "org" role, merges the same entity across roles by AFM,
 * and sorts by total amount descending.
 * @param {Array} relationships - Entity relationship rows
 * @returns {Array} Counterpart entities
 */
export const groupCounterpartRelationships = (relationships) => {
  if (!Array.isArray(relationships) || relationships.length === 0) return [];

  const grouped = new Map();

  relationships.forEach((entry) => {
    if ((entry.role || '').toLowerCase() === 'org') return;

    const key = entry.entity?.afm || `${entry.entity?.name || ''}-${entry.role || ''}`;
    const existing = grouped.get(key);

    if (existing) {
      existing.total_amount = (existing.total_amount || 0) + (entry.total_amount || 0);
      existing.occurrences = (existing.occurrences || 1) + (entry.occurrences || 1);
      return;
    }

    grouped.set(key, {
      ...entry,
      total_amount: entry.total_amount || 0,
      occurrences: entry.occurrences || 1,
    });
  });

  return Array.from(grouped.values()).sort(
    (a, b) => (b.total_amount || 0) - (a.total_amount || 0)
  );
};

/**
 * Extract counterpart entities from preloaded decision data.
 * @param {Object} decision - The decision object with preloaded entities array
 * @returns {Array|null} Counterpart entities or null
 */
export const getCounterpartEntities = (decision) => {
  if (!decision?.entities || !Array.isArray(decision.entities)) return null;
  return groupCounterpartRelationships(decision.entities);
};

/**
 * Decision-grain total for the card/detail hero.
 * Never falls back to relationship grain when the explicit field exists.
 */
export const getDecisionTotalAmount = (
  decision,
  entityRelationships,
  hasPreloadedEntityData,
  mainRecipient = null
) => {
  if (decision?.has_invalid_amount) return null;

  if (decision?.has_corrected_amounts && decision?.corrected_amount != null) {
    return decision.corrected_amount;
  }

  if (decision?.decision_total_amount !== undefined) {
    return decision.decision_total_amount;
  }

  return getTotalAmount(decision, entityRelationships, hasPreloadedEntityData, mainRecipient);
};

/**
 * Relationship-grain amount for the viewed counterpart, when the list was
 * scoped to a relationship or AFM entity.
 */
export const getCounterpartAmount = (decision) => {
  if (decision?.counterpart_amount === undefined) return null;
  return decision.counterpart_amount;
};
