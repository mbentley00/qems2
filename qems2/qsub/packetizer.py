__author__ = 'mbentley'

import re
import json
import random
import string

from datetime import datetime
from django.utils import timezone

from qems2.qsub.models import *
from qems2.qsub.utils import *
from qems2.qsub.model_utils import *

# TODO: Add tests
def create_acf_packet(qset, packet_name, created_by, regular_distribution, tiebreaker_distribution):
    packet = Packet.objects.create(question_set=qset, packet_name=packet_name, created_by=created_by, packet_type=ACF_PACKET)
    packet.save()
    create_period_recursive(question_set, ACF_REGULAR_PERIOD, regular_distribution, packet)
    create_period_recursive(question_set, ACF_TIEBREAKER_PERIOD, tiebreaker_distribution, packet)
    
# TODO: Add tests
def create_vhsl_packet(qset, tossup_distribution, bonus_distribution, tiebreaker_distribution):
    packet = Packet.objects.create(question_set=qset, packet_name=packet_name, created_by=created_by, packet_type=VHSL_PACKET)
    packet.save()
    create_period_recursive(question_set, VHSL_TOSSUP_PERIOD, tossup_distribution, packet)
    create_period_recursive(question_set, VHSL_BONUS_PERIOD, bonus_distribution, packet)
    create_period_recursive(question_set, VHSL_TIEBREAKER_PERIOD, tiebreaker_distribution, packet)
    
# Creates a new period, figures out if it needs to create a new period entry, populates
# PeriodWideCategoryEntries and OnePeriodCategoryEntries appropriately
# TODO: Add tests
def create_period_recursive(question_set, period_type, distribution, packet):
    pwe, created = PeriodWideEntry.objects.get_or_create(question_set=qset, period_type=period_type, distribution=distribution)
    pwe.period_count += 1
    pwe.save()
    
    if (created):
        create_period_wide_category_entries(pwe)
        
    period = Period.objects.create(name=period_type, packet=packet, period_wide_entry=pwe)        
    create_one_period_category_entries(pwe, period)    

# TODO: Add tests
def create_period_wide_category_entries(period_wide_entry):
    categories = CategoryEntry.objects.filter(distribution=period_wide_entry.distribution)
    for category in categories:
        pwce = PeriodWideCategoryEntry.objects.create(period_wide_entry=period_wide_entry, category_entry=category)
        pwce.save()

# TODO: Add tests
def create_one_period_category_entries(period_wide_entry, period):
    period_wide_category_entries = PeriodWideCategoryEntry.objects.filter(period_wide_entry=period_wide_entry)
    for pwce in period_wide_category_entry:
        opce = OnePeriodCategoryEntry.objects.create(period=period, period_wide_category_entry=pwce)
        opce.save()

# TODO: Add tests
# set the total questions to be an integer, and then store the fractions for random selection
def assign_pwce(pwce_list, packet_count, total_acf_tossup, total_acf_bonus, total_vhsl_bonus):
    cur_acf_tossup_count = 0
    cur_acf_bonus_count = 0
    cur_vhsl_bonus_count = 0
    
    acf_tossup_fractions = []
    acf_bonus_fractions = []
    vhsl_bonus_fractions = []
    
    for pwce in pwce_list:            
        pwce.acf_tossup_total_across_periods = int(pwce.category_entry_for_distribution.acf_tossup_fraction * packet_count)
        cur_acf_tossup_count += pwce.acf_tossup_total_across_periods            
        acf_tossup_fractions = get_fraction_array(pwce, pwce.acf_tossup_total_across_periods)
                    
        pwce.acf_bonus_total_across_periods = int(pwce.category_entry_for_distribution.acf_bonus_fraction * packet_count)
        cur_acf_bonus_count += pwce.acf_bonus_total_across_periods                        
        acf_bonus_fractions = get_fraction_array(pwce, pwce.acf_bonus_total_across_periods)

        pwce.vhsl_bonus_total_across_periods = int(pwce.category_entry_for_distribution.vhsl_bonus_fraction * packet_count)
        cur_vhsl_bonus_count += pwce.vhsl_bonus_total_across_periods            
        vhsl_bonus_fractions = get_fraction_array(pwce, pwce.vhsl_bonus_total_across_periods)
        
        pwce.save()
    
    get_pwce_from_fractions(acf_tossup_fractions, ACF_STYLE_TOSSUP, total_acf_tossup - cur_acf_tossup_count)        
    get_pwce_from_fractions(acf_bonus_fractions, ACF_STYLE_BONUS, total_acf_bonus - cur_acf_bonus_count)
    get_pwce_from_fractions(vhsl_bonus_fractions, VHSL_BONUS, total_vhsl_bonus - cur_vhsl_bonus_count)    
    
def get_fraction_array(pwce, value):
    fractions = []
    fraction = round(round(value - int(value), 4) * 1000, 0)
    print("Fraction before rounding: " + str(fraction))
    fraction = int(fraction)
    print("Fraction after rounding: " + str(fraction))
    for i in range(0, fraction):
        fractions.append(pwce)
    
    return fractions    

# TODO: Add tests        
def get_pwce_from_fractions(fractions, question_type, items_to_process, seed=-1):
    if (seed != -1):
        random.seed(seed)
    else:
        random.seed()
    
    pwce_list = []
    cur_items_processed = 0
    
    # Break fraction ties based on probability
    while (cur_items_processed < items_to_process and len(fractions) > 0):
        index = random.randint(0, len(fractions) - 1)
        pwce = fractions[index]
        
        cur_items_processed += 1
        
        if (question_type == ACF_STYLE_TOSSUP):
            pwce.acf_tossup_total_across_periods += 1
            pwce.save()
        elif (question_type == ACF_STYLE_BONUS):
            pwce.acf_bonus_total_across_periods += 1
            pwce.save()
        elif (question_type == VHSL_BONUS):
            pwce.vhsl_bonus_total_across_periods += 1
            pwce.save()
                    
        # Remove this from the list of eligible categories to choose from
        for i in range(len(fractions) - 1, 0):
            if (fractions[i] == pwce):
                fractions.pop(i)
                
    return pwce_list

# A category entry might be a sub-sub or sub category meaning that it has
# 1 or 2 parent categories.  This method returns the whole set
def get_parents_from_category_entry(category_entry):
    if (category_entry.category_type == CATEGORY):
        return category_entry, None, None
    elif (category_entry.category_type == SUB_CATEGORY):
        category = None
        try:
            category = CategoryEntry.objects.get(category_name=category_entry.category_name, category_type=CATEGORY)
        except Exception as ex:
            print("Could not find parent for: " + str(category_entry))

        return category, category_entry, None
    else:
        category = None
        try:
            category = CategoryEntry.objects.get(category_name=category_entry.category_name, category_type=CATEGORY)
        except Exception as ex:
            print("Could not find parent for: " + str(category_entry))

        sub_category = None
        try:
            sub_category = CategoryEntry.objects.get(category_name=category_entry.category_name, sub_category_name=category_entry.sub_category_name, category_type=SUB_CATEGORY)
        except Exception as ex:
            print("Could not find parent for: " + str(category_entry))
                
        return category, sub_category, category_entry

def get_parents_from_category_entry_for_distribution(cefd):
    category_entry = cefd.category_entry
    ce_cat, ce_subcat, ce_subsubcat = get_parents_from_category_entry(category_entry)
    cat = None
    subcat = None
    subsubcat = None
    
    if (ce_cat is not None):
        cat = CategoryEntryForDistribution.objects.get(distribution=cefd.distribution, category_entry=ce_cat)

    if (ce_subcat is not None):
        subcat = CategoryEntryForDistribution.objects.get(distribution=cefd.distribution, category_entry=ce_subcat)

    if (ce_subsubcat is not None):
        subsubcat = CategoryEntryForDistribution.objects.get(distribution=cefd.distribution, category_entry=ce_subsubcat)
                
    return cat, subcat, subsubcat

def get_parents_from_period_wide_category_entry(pwce):
    cefd = pwce.category_entry_for_distribution
    cefd_cat, cefd_subcat, cefd_subsubcat = get_parents_from_category_entry_for_distribution(cefd)
    cat = None
    subcat = None
    subsubcat = None
    if (cefd_cat is not None):
        cat = PeriodWideCategoryEntry.objects.get(period_wide_entry=pwce.period_wide_entry, category_entry_for_distribution=cefd_cat)

    if (cefd_subcat is not None):
        subcat = PeriodWideCategoryEntry.objects.get(period_wide_entry=pwce.period_wide_entry, category_entry_for_distribution=cefd_subcat)

    if (cefd_subsubcat is not None):
        subsubcat = PeriodWideCategoryEntry.objects.get(period_wide_entry=pwce.period_wide_entry, category_entry_for_distribution=cefd_subsubcat)
        
    return cat, subcat, subsubcat

def get_period_entries_from_category_entry(category_entry, period):   
    dist = period.period_wide_entry.distribution
    
    cefd = CategoryEntryForDistribution.objects.get(distribution=dist, category_entry=category_entry)
    pwce = PeriodWideCategoryEntry.objects.get(period_wide_entry=period.period_wide_entry, category_entry_for_distribution=cefd)
    opce = OnePeriodCategoryEntry.objects.get(period=period, period_wide_category_entry=pwce)
    return pwce, opce

class DistributionRequirement():
    acf_tossups_written = 0
    acf_tossups_needed = 0
    acf_bonuses_written = 0
    acf_bonuses_needed = 0
    vhsl_bonuses_written = 0
    vhsl_bonuses_needed = 0
    category_entry = None
    period_name = ''
    
    def __init__(self, category_entry):
        self.category_entry = category_entry
    
    def __str__(self):
        return str(self.category_entry)
    
    def is_requirement_satisfied(self):
        if (self.acf_tossups_written < self.acf_tossups_needed):
            return False
            
        if (self.acf_bonuses_written < self.acf_bonuses_needed):
            return False
            
        if (self.vhsl_bonuses_writen < self.vhsl_bonuses_needed):
            return False
            
        return True


#########################################################################
# Auto-packetization
#
# Assigns every tossup and bonus in a set to a packet so that each packet
# follows per-category quotas, spreads subcategories across the whole
# tournament, and orders questions within each packet semi-randomly with
# the major categories balanced by quarter.  Questions beyond the regular
# per-packet counts become tiebreakers, which are exempt from the quota
# caps.
#########################################################################

import math

def get_path_parts(dist_entry):
    """Category path tuple for a DistributionEntry, e.g.
    ('History', 'American', '1865-1945')."""
    if dist_entry is None:
        return ()
    parts = [dist_entry.category]
    if dist_entry.subcategory:
        for sub in dist_entry.subcategory.split(' - '):
            sub = sub.strip()
            if sub:
                parts.append(sub)
    return tuple(parts)

def _quota_cap(value):
    """Per-packet cap implied by a possibly-fractional quota: 1.5 allows 2."""
    if value is None:
        return None
    return int(math.ceil(float(value) - 1e-9))

def _combined_cap(quota):
    """Cap on tossups+bonuses combined for a path whose quota is fractional.
    1.5/1.5 caps the combined count at 3 even though each type allows 2.
    A distribution rule's `max_q` ("at most one, either type") caps it too."""
    caps = []
    max_tu = quota.get('max_tu')
    max_bs = quota.get('max_bs')
    if max_tu is not None and max_bs is not None:
        caps.append(int(math.ceil(float(max_tu) + float(max_bs) - 1e-9)))
    if quota.get('max_q') is not None:
        caps.append(int(quota['max_q']))
    return min(caps) if caps else None

POOL = '__pool__'
RULES = '__rules__'
GROUP = '__group__'


def _under(parts, members):
    """Whether a question at `parts` falls under any of the paths `members`."""
    return any(m and parts[:len(m)] == m for m in members)

def pool_map(quotas):
    """{top-level category: pool key} for the pools in a quota dict. A pool is
    a line of a per-packet distribution covering several top-level categories
    that share one count ("1 / 1 Geo / CE / Other Academic"); its quota is
    keyed (POOL, name) and lists its members."""
    out = {}
    for key, quota in quotas.items():
        if key and key[0] == POOL:
            for member in quota.get('members', ()):
                out.setdefault(member, key)
    return out

class PacketTarget:
    """Mutable per-packet assignment state."""

    # Set by auto_packetize when the quotas have pools in them.
    pool_of = {}
    # ("pool", members) / ("category", path) / ("groups", ((key, members),...))
    # for each "tossup and bonus never from the same ..." rule;
    # ((key, member paths), ...) for every group with limits (a link between
    # sibling rows of a distribution); and ("pool", members, n) / ("path",
    # path, n) for every "no sub-category more than n a packet" rule. All
    # are set by auto_packetize.
    different = ()
    groups = ()
    child_caps = ()

    def group_keys(self, parts):
        return [key for key, members in self.groups if _under(parts, members)]

    def __init__(self, packet, index):
        self.packet = packet
        self.index = index
        self.tu_counts = {}   # path prefix tuple -> count of regular tossups
        self.bs_counts = {}
        self.tossups = []     # (question, path_parts)
        self.bonuses = []
        self.tb_tossups = []  # tiebreakers
        self.tb_bonuses = []

    def counts(self, qtype):
        return self.tu_counts if qtype == 'tu' else self.bs_counts

    def regular(self, qtype):
        return self.tossups if qtype == 'tu' else self.bonuses

    def combined_count(self, prefix):
        return self.tu_counts.get(prefix, 0) + self.bs_counts.get(prefix, 0)

    def can_take(self, parts, qtype, per_packet_limit, quotas):
        if len(self.regular(qtype)) >= per_packet_limit:
            return False
        counts = self.counts(qtype)
        max_key = 'max_tu' if qtype == 'tu' else 'max_bs'
        keys = [parts[:i] for i in range(1, len(parts) + 1)]
        if parts and parts[0] in self.pool_of:
            keys.append(self.pool_of[parts[0]])
        keys.extend(self.group_keys(parts))
        for prefix in keys:
            quota = quotas.get(prefix)
            if not quota:
                continue
            cap = _quota_cap(quota.get(max_key))
            if cap is not None and counts.get(prefix, 0) >= cap:
                return False
            combined = _combined_cap(quota)
            if combined is not None and self.combined_count(prefix) >= combined:
                return False
        for kind, scope, limit in self.child_caps:
            if kind == 'pool':
                child = parts[:1] if parts and parts[0] in scope else None
            else:
                child = (parts[:len(scope) + 1]
                         if len(parts) > len(scope) and parts[:len(scope)] == scope else None)
            if child is not None and self.combined_count(child) >= limit:
                return False
        member = self.member_taken_by_other_type(parts, qtype)
        return member is None

    def member_taken_by_other_type(self, parts, qtype):
        """The member a "different members" rule says this question would
        share with the packet's other type, or None if there is no clash."""
        other = self.bs_counts if qtype == 'tu' else self.tu_counts
        for kind, scope in self.different:
            if kind == 'groups':
                member = next((key for key, members in scope if _under(parts, members)), None)
            elif kind == 'pool':
                member = parts[:1] if parts and parts[0] in scope else None
            else:
                member = (parts[:len(scope) + 1]
                          if len(parts) > len(scope) and parts[:len(scope)] == scope else None)
            if member and other.get(member):
                return member
        return None

    def take(self, question, parts, qtype):
        self.regular(qtype).append((question, parts))
        counts = self.counts(qtype)
        for i in range(1, len(parts) + 1):
            prefix = parts[:i]
            counts[prefix] = counts.get(prefix, 0) + 1
        if parts and parts[0] in self.pool_of:
            pool = self.pool_of[parts[0]]
            counts[pool] = counts.get(pool, 0) + 1
        for key in self.group_keys(parts):
            counts[key] = counts.get(key, 0) + 1

    def group_need(self, parts, qtype, quotas):
        """How far this packet is below a minimum of a group the question
        belongs to, for this type or either type. The dealer sends a question
        where it is still needed before anywhere else."""
        min_key = 'min_tu' if qtype == 'tu' else 'min_bs'
        need = 0
        for key in self.group_keys(parts):
            q = quotas.get(key) or {}
            if q.get(min_key) is not None:
                need = max(need, q[min_key] - self.counts(qtype).get(key, 0))
            if q.get('min_q') is not None:
                need = max(need, q['min_q'] - self.combined_count(key))
        return need

def _interleave_groups(groups, rnd):
    """Round-robin merge of question groups so that consecutive questions
    come from different subcategories as much as possible."""
    for group in groups:
        rnd.shuffle(group)
    groups = sorted(groups, key=len, reverse=True)
    merged = []
    i = 0
    while True:
        added = False
        for group in groups:
            if i < len(group):
                merged.append(group[i])
                added = True
        if not added:
            break
        i += 1
    return merged

def _compute_budgets(by_top, qtype, quotas, num_targets, capacity):
    """Regular-phase deal budget per top category: its per-packet minimum
    times the packet count (or everything available without a quota).  When
    the budgets exceed total capacity -- the quotas over-subscribe the packet
    size -- scale them proportionally so small categories dealt late aren't
    squeezed out entirely."""
    min_key = 'min_tu' if qtype == 'tu' else 'min_bs'
    budgets = {}
    avail = {}
    for top, leaf_groups in by_top.items():
        avail[top] = sum(len(v) for v in leaf_groups.values())
        quota = quotas.get(top)
        minimum = quota.get(min_key) if quota else None
        if minimum is not None:
            budgets[top] = min(avail[top], int(round(float(minimum) * num_targets)))
        else:
            budgets[top] = avail[top]

    # A pool's members have no minimum of their own: they share the pool's,
    # in proportion to what has been written in each.
    pools = {}
    for top in budgets:
        key = pool_map(quotas).get(top[0]) if top else None
        if key is not None and not quotas.get(top):
            pools.setdefault(key, []).append(top)
    for key, members in pools.items():
        minimum = quotas[key].get(min_key)
        if minimum is None:
            continue
        want = int(round(float(minimum) * num_targets))
        weights = [avail[m] for m in members]
        if sum(weights) <= want:
            continue
        shares = [want * w / float(sum(weights)) for w in weights]
        floors = [int(x) for x in shares]
        for i in sorted(range(len(members)), key=lambda i: shares[i] - floors[i],
                        reverse=True)[:want - sum(floors)]:
            floors[i] += 1
        for m, f in zip(members, floors):
            budgets[m] = min(avail[m], f)

    total = sum(budgets.values())
    if total > capacity:
        scaled = {top: budgets[top] * capacity / float(total) for top in budgets}
        floors = {top: int(scaled[top]) for top in budgets}
        remainder = capacity - sum(floors.values())
        for top in sorted(budgets, key=lambda t: scaled[t] - floors[t], reverse=True)[:remainder]:
            floors[top] += 1
        budgets = {top: min(floors[top], avail[top]) for top in budgets}
    return budgets

def _deal_questions(questions, qtype, targets, per_packet_limit, quotas, rnd):
    """Deal questions of one type into packets.  Returns leftovers that no
    packet could legally take."""
    # Group by top category, then by leaf path within the category
    by_top = {}
    for question, parts in questions:
        top = parts[:1] if parts else ()
        by_top.setdefault(top, {}).setdefault(parts, []).append((question, parts))

    budgets = _compute_budgets(by_top, qtype, quotas, len(targets),
                               per_packet_limit * len(targets))

    leftovers = []
    # Deal biggest categories first so their per-packet spread is the least
    # constrained by earlier choices
    for top in sorted(by_top, key=lambda t: -sum(len(v) for v in by_top[t].values())):
        leaf_groups = [group for _, group in sorted(by_top[top].items())]
        ordered = _interleave_groups(leaf_groups, rnd)

        # Questions beyond the budget become tiebreakers.  Without this,
        # over-supplied categories dealt early fill the packets and crowd out
        # the categories dealt later.
        budget = budgets[top]
        if len(ordered) > budget:
            leftovers.extend(ordered[budget:])
            ordered = ordered[:budget]

        for question, parts in ordered:
            candidates = [t for t in targets if t.can_take(parts, qtype, per_packet_limit, quotas)]
            if not candidates:
                leftovers.append((question, parts))
                continue
            # Prefer packets with the fewest of this top category (counting
            # both question types so fractional quotas alternate 2+1/1+2),
            # then the emptiest packet -- keeping fill balanced so packets
            # never run out of room for categories dealt later -- and then
            # the fewest of this leaf to spread subcategories
            candidates.sort(key=lambda t: (
                t.counts(qtype).get(parts[:1], 0) if parts else 0,
                -t.group_need(parts, qtype, quotas),
                t.combined_count(parts[:1]) if parts else 0,
                len(t.regular(qtype)),
                t.counts(qtype).get(parts, 0),
                rnd.random()))
            candidates[0].take(question, parts, qtype)
    return leftovers

def _top_of(item):
    parts = item[1]
    return parts[0] if parts else ''

def _order_within_packet(items, rnd):
    """Semi-random order with major categories balanced by quarter and no
    two consecutive questions from the same top category."""
    if len(items) <= 1:
        return list(items)

    quarters = [[] for _ in range(4)]
    by_top = {}
    for item in items:
        by_top.setdefault(_top_of(item), []).append(item)

    # Deal each category's questions round-robin into quarters, starting at a
    # random quarter, so e.g. 4 literature questions land one per quarter
    for top in sorted(by_top, key=lambda t: -len(by_top[t])):
        group = by_top[top]
        rnd.shuffle(group)
        start = rnd.randrange(4)
        for i, item in enumerate(group):
            quarters[(start + i) % 4].append(item)

    for quarter in quarters:
        rnd.shuffle(quarter)
    ordered = [item for quarter in quarters for item in quarter]

    # Fix-up passes: break same-category adjacencies by swapping with a
    # position where neither side ends up adjacent to a matching category
    for _ in range(3):
        clean = True
        for i in range(len(ordered) - 1):
            if _top_of(ordered[i]) != _top_of(ordered[i + 1]):
                continue
            clean = False
            for j in range(len(ordered)):
                if abs(j - i) <= 1:
                    continue
                a, b = ordered[i + 1], ordered[j]
                if _top_of(b) == _top_of(ordered[i]):
                    continue
                neighbors_j = [k for k in (j - 1, j + 1) if 0 <= k < len(ordered) and k != i + 1]
                if any(_top_of(ordered[k]) == _top_of(a) for k in neighbors_j):
                    continue
                if i + 2 < len(ordered) and i + 2 != j and _top_of(b) == _top_of(ordered[i + 2]):
                    continue
                ordered[i + 1], ordered[j] = b, a
                break
        if clean:
            break
    if any(_top_of(a) == _top_of(b) for a, b in zip(ordered, ordered[1:])):
        ordered = _interleave(ordered)
    return ordered


def _interleave(ordered):
    """No two neighbors from the same top category, whenever that is possible:
    each step takes the category with the most left (not the one just used),
    ties going to whichever comes first in ``ordered``. Each category keeps
    its own order, so the quarter spread above mostly survives."""
    queues = {}
    for pos, item in enumerate(ordered):
        queues.setdefault(_top_of(item), []).append((pos, item))
    out, prev = [], None
    while len(out) < len(ordered):
        choices = [t for t in queues if queues[t] and t != prev] or [prev]
        top = min(choices, key=lambda t: (-len(queues[t]), queues[t][0][0]))
        out.append(queues[top].pop(0)[1])
        prev = top
    return out

def _offset_bonuses(tossups, bonuses, rnd):
    """Avoid a bonus sharing its position's top category with the tossup at
    the same question number (same category tossup leading into same
    category bonus)."""
    for i in range(min(len(tossups), len(bonuses))):
        if _top_of(bonuses[i]) != _top_of(tossups[i]):
            continue
        for j in range(len(bonuses)):
            if j == i:
                continue
            if j < len(tossups) and _top_of(bonuses[i]) == _top_of(tossups[j]):
                continue
            if _top_of(bonuses[j]) == _top_of(tossups[i]):
                continue

            # Keep bonus adjacency intact at both positions
            def adjacency_ok(pos, item):
                for k in (pos - 1, pos + 1):
                    if 0 <= k < len(bonuses) and k != i and k != j and _top_of(bonuses[k]) == _top_of(item):
                        return False
                return True

            if adjacency_ok(i, bonuses[j]) and adjacency_ok(j, bonuses[i]):
                bonuses[i], bonuses[j] = bonuses[j], bonuses[i]
                break
    return bonuses

def build_quota_dict(qset):
    """Read the saved PacketizationEntry rows for a set into the quota dict
    used by auto_packetize. A set on a per-packet distribution adds one quota
    per pool line, keyed (POOL, name); one per link between sibling rows,
    keyed (GROUP, line id, parent, link); and its rules."""
    quotas = {}
    for entry in PacketizationEntry.objects.filter(question_set=qset):
        path = tuple(p.strip() for p in entry.path.split(' - ') if p.strip())
        quotas[path] = {
            'min_tu': entry.min_tossups,
            'max_tu': entry.max_tossups,
            'min_bs': entry.min_bonuses,
            'max_bs': entry.max_bonuses,
        }
    if getattr(qset, 'per_packet_distribution', False):
        spelled = {}
        for e in qset.distribution.distributionentry_set.all():
            if e.category:
                spelled.setdefault(e.category.strip().lower(), e.category.strip())

        def spell(path):
            parts = tuple(p.strip() for p in (path or '').split(' - ') if p.strip())
            return (spelled.get(parts[0].lower(), parts[0]),) + parts[1:] if parts else ()

        from qems2.qsub import distribution_lines as dl
        for line in qset.distribution_lines.prefetch_related('items'):
            members = tuple(spelled.get(c.lower(), c) for c in line.category_list())
            if line.is_pool:
                quotas[(POOL, line.name)] = {
                    'min_tu': line.tossups, 'max_tu': line.tossups,
                    'min_bs': line.bonuses, 'max_bs': line.bonuses,
                    'members': members,
                }
            items = list(line.items.all())
            for parent, link, idx in dl.link_sets(items, dl.line_links(line, items)):
                (min_tu, max_tu), (min_bs, max_bs), (min_q, max_q) = dl.link_bounds(items, idx)
                quotas[(GROUP, line.id, parent, link)] = {
                    'min_tu': min_tu, 'max_tu': max_tu, 'min_bs': min_bs, 'max_bs': max_bs,
                    'min_q': min_q, 'max_q': max_q,
                    'paths': tuple(spell(items[i].path) for i in idx),
                    'label': '{0} - {1}'.format(line.name, dl.link_label(items, idx))}
            if line.child_max:
                cap = (('pool', frozenset(members)) if line.is_pool else ('path', members[:1]))
                quotas[(RULES, 'child_max', line.id, '')] = {'child_max': cap + (line.child_max,)}
            for it in items:
                if it.child_max:
                    quotas[(RULES, 'child_max', line.id, it.path)] = {
                        'child_max': ('path', spell(it.path), it.child_max)}
            if line.groups_differ:
                scope = ('pool', frozenset(members)) if line.is_pool else ('category', members[:1])
                quotas[(RULES, 'different', line.name)] = {'different': scope}
        # Top-level lines linked to share their slots.
        for link, linked in dl.top_link_sets(qset):
            (min_tu, max_tu), (min_bs, max_bs), (min_q, max_q) = dl.top_link_bounds(linked)
            quotas[(GROUP, 'top', link)] = {
                'min_tu': min_tu, 'max_tu': max_tu, 'min_bs': min_bs, 'max_bs': max_bs,
                'min_q': min_q, 'max_q': max_q,
                'paths': tuple(spell(c) for l in linked for c in l.category_list()),
                'label': ' + '.join(l.name for l in linked)}
    return quotas


def group_settings(quotas):
    """((key, member paths), ...) for every group in a quota dict."""
    return tuple((key, q['paths']) for key, q in quotas.items() if key[:1] == (GROUP,))


def rule_settings(quotas):
    """The "different members" rules in a quota dict, as PacketTarget wants
    them."""
    return tuple(q['different'] for key, q in quotas.items()
                 if key[:2] == (RULES, 'different'))


def child_cap_settings(quotas):
    """The "no sub-category more than n a packet" rules in a quota dict, as
    PacketTarget wants them."""
    return tuple(q['child_max'] for key, q in quotas.items()
                 if key[:2] == (RULES, 'child_max'))

# EXTRAS_PACKET_NAME comes from utils
def get_or_create_extras_packet(qset, created_by):
    packet = Packet.objects.filter(question_set=qset, packet_name=EXTRAS_PACKET_NAME).first()
    if packet is None:
        packet = Packet.objects.create(question_set=qset, packet_name=EXTRAS_PACKET_NAME,
                                       created_by=created_by)
    return packet

def _ensure_packets(qset, num_packets, created_by):
    """Use the set's existing packets (sorted by name) and create more if
    needed to reach num_packets."""
    packets = list(Packet.objects.filter(question_set=qset)
                   .exclude(packet_name=EXTRAS_PACKET_NAME).order_by('packet_name'))
    if len(packets) >= num_packets:
        return packets[:num_packets]

    # Try to continue the existing naming scheme ("Round 01" -> "Round 11")
    base = 'Packet'
    if packets:
        m = re.match(r'^(.*?)\s*\d+$', packets[-1].packet_name)
        if m and m.group(1).strip():
            base = m.group(1).strip()
    existing_names = set(p.packet_name for p in packets)
    next_num = len(packets) + 1
    while len(packets) < num_packets:
        name = '{0} {1:02d}'.format(base, next_num)
        next_num += 1
        if name in existing_names:
            continue
        packet = Packet.objects.create(question_set=qset, packet_name=name, created_by=created_by)
        packets.append(packet)
    packets.sort(key=lambda p: p.packet_name)
    return packets[:num_packets]

def auto_packetize(qset, num_packets, tossups_per_packet, bonuses_per_packet,
                   quotas, created_by, seed=None):
    """Assign every tossup and bonus in the set to a packet.

    Overwrites all existing packet assignments.  quotas maps category path
    tuples to per-packet {'min_tu','max_tu','min_bs','max_bs'} values
    (Decimals or None).  Returns a report dict.
    """
    rnd = random.Random(seed)
    packets = _ensure_packets(qset, num_packets, created_by)
    targets = [PacketTarget(p, i) for i, p in enumerate(packets)]
    pools = pool_map(quotas)
    different = rule_settings(quotas)
    groups = group_settings(quotas)
    child_caps = child_cap_settings(quotas)
    for t in targets:
        t.pool_of = pools
        t.different = different
        t.groups = groups
        t.child_caps = child_caps

    tossups = [(t, get_path_parts(t.category)) for t in
               Tossup.objects.filter(question_set=qset).select_related('category')]
    bonuses = [(b, get_path_parts(b.category)) for b in
               Bonus.objects.filter(question_set=qset).select_related('category')]

    tu_left = _deal_questions(tossups, 'tu', targets, tossups_per_packet, quotas, rnd)
    bs_left = _deal_questions(bonuses, 'bs', targets, bonuses_per_packet, quotas, rnd)

    # Second chance for leftovers the budget pass set aside: a packet takes one
    # only if it can do so LEGALLY — free regular slot and within every category
    # cap on the question's path. (This pass used to look at the slot count
    # alone, which is how a 5th Literature tossup landed in a packet capped at
    # 4.) Anything with no legal home falls through to Extras below.
    still_tu = []
    for question, parts in tu_left:
        open_targets = [t for t in targets
                        if t.can_take(parts, 'tu', tossups_per_packet, quotas)]
        if open_targets:
            open_targets.sort(key=lambda t: (len(t.tossups), t.combined_count(parts[:1]) if parts else 0, rnd.random()))
            open_targets[0].take(question, parts, 'tu')
        else:
            still_tu.append((question, parts))
    still_bs = []
    for question, parts in bs_left:
        open_targets = [t for t in targets
                        if t.can_take(parts, 'bs', bonuses_per_packet, quotas)]
        if open_targets:
            open_targets.sort(key=lambda t: (len(t.bonuses), t.combined_count(parts[:1]) if parts else 0, rnd.random()))
            open_targets[0].take(question, parts, 'bs')
        else:
            still_bs.append((question, parts))

    # Questions that don't fit anywhere go to the Extras packet, which is
    # also where new questions land by default once a set is packetized.
    # Always created so the default exists even when nothing overflows.
    extras_packet = get_or_create_extras_packet(qset, created_by)
    extras_target = PacketTarget(extras_packet, len(targets))
    extras_target.pool_of = pools
    # Extras holds what is left over and owes no category anything, so the
    # shortfall checks below look at the real packets only.
    regular_targets = list(targets)
    for question, parts in still_tu:
        extras_target.take(question, parts, 'tu')
    for question, parts in still_bs:
        extras_target.take(question, parts, 'bs')
    targets.append(extras_target)
    if still_tu or still_bs:
        report_overflow = '{0} tossup(s) and {1} bonus(es) did not fit and were placed in the {2} packet'.format(
            len(still_tu), len(still_bs), EXTRAS_PACKET_NAME)
    else:
        report_overflow = None

    # Order each packet and persist.  bulk_update skips per-question save
    # signals (search indexes don't cover packet/number), which matters when
    # rewriting several hundred questions.
    report = {'packets': [], 'warnings': []}
    if report_overflow:
        report['warnings'].append(report_overflow)
    changed_tossups = []
    changed_bonuses = []
    for target in targets:
        ordered_tu = _order_within_packet(target.tossups, rnd)
        ordered_bs = _order_within_packet(target.bonuses, rnd)
        ordered_bs = _offset_bonuses(ordered_tu, ordered_bs, rnd)

        for number, (question, parts) in enumerate(ordered_tu + target.tb_tossups, start=1):
            question.packet = target.packet
            question.question_number = number
            changed_tossups.append(question)
        for number, (question, parts) in enumerate(ordered_bs + target.tb_bonuses, start=1):
            question.packet = target.packet
            question.question_number = number
            changed_bonuses.append(question)

        top_counts = {}
        for _, parts in target.tossups:
            top = parts[0] if parts else '(none)'
            top_counts.setdefault(top, [0, 0])[0] += 1
        for _, parts in target.bonuses:
            top = parts[0] if parts else '(none)'
            top_counts.setdefault(top, [0, 0])[1] += 1
        report['packets'].append({
            'packet': target.packet,
            'tossups': len(target.tossups),
            'bonuses': len(target.bonuses),
            'tiebreaker_tossups': len(target.tb_tossups),
            'tiebreaker_bonuses': len(target.tb_bonuses),
            'category_counts': {top: '{0}/{1}'.format(c[0], c[1]) for top, c in sorted(top_counts.items())},
        })

    Tossup.objects.bulk_update(changed_tossups, ['packet', 'question_number'], batch_size=200)
    Bonus.objects.bulk_update(changed_bonuses, ['packet', 'question_number'], batch_size=200)

    # Group minimums a packet ended up short of: the packetizer never breaks
    # a maximum to meet one, so this is where a set short of questions shows.
    for key, quota in sorted(quotas.items(), key=lambda kv: str(kv[0])):
        if key[:1] != (GROUP,):
            continue
        for min_key, label, count in (
                ('min_tu', 'tossups', lambda t: t.tu_counts.get(key, 0)),
                ('min_bs', 'bonuses', lambda t: t.bs_counts.get(key, 0)),
                ('min_q', 'questions', lambda t: t.combined_count(key))):
            minimum = quota.get(min_key)
            if not minimum:
                continue
            short = [t.packet.packet_name for t in regular_targets if count(t) < minimum]
            if short:
                report['warnings'].append(
                    '{0}: {1} packet(s) have fewer than {2} {3}: {4}'.format(
                        quota['label'], len(short), minimum, label,
                        ', '.join(short[:5]) + ('...' if len(short) > 5 else '')))

    # Report quota shortfalls at the top level
    from qems2.qsub.distribution_lines import fmt
    for path, quota in sorted(quotas.items(), key=lambda kv: str(kv[0])):
        if len(path) != 1:
            continue
        for qtype, min_key in (('tu', 'min_tu'), ('bs', 'min_bs')):
            minimum = quota.get(min_key)
            if minimum is None:
                continue
            label = 'tossups' if qtype == 'tu' else 'bonuses'

            # Set-wide: did the category get its intended share of regular slots?
            intended = int(round(float(minimum) * len(regular_targets)))
            placed = sum(t.counts(qtype).get(path, 0) for t in regular_targets)
            if placed < intended:
                report['warnings'].append(
                    '{0}: only {1} of the intended {2} regular {3} were placed '
                    '(the quotas may add up to more than the packet size, or too few are written)'.format(
                        ' - '.join(path), placed, intended, label))

            floor_min = int(float(minimum))
            short = [t.packet.packet_name for t in regular_targets
                     if t.counts(qtype).get(path, 0) < floor_min]
            if short:
                report['warnings'].append(
                    '{0}: {1} packet(s) below the minimum of {2} {3} ({4})'.format(
                        ' - '.join(path), len(short), fmt(minimum), label,
                        ', '.join(short[:5]) + ('...' if len(short) > 5 else '')))

    return report


#########################################################################
# Placing only what is unpacketized
#
# The packet grid's "Assign unpacketized to packets". Unlike auto_packetize
# it moves nothing that is already placed: the packets are taken as they
# stand, and each loose question goes only where the same rules allow it.
#########################################################################

def _packet_need(target, parts, qtype, quotas):
    """How far this packet is below a minimum the question counts towards:
    its top-level category's, its pool's, or a linked group's."""
    min_key = 'min_tu' if qtype == 'tu' else 'min_bs'
    need = target.group_need(parts, qtype, quotas)
    keys = [parts[:1]] if parts else []
    if parts and parts[0] in target.pool_of:
        keys.append(target.pool_of[parts[0]])
    for key in keys:
        quota = quotas.get(key) or {}
        if quota.get(min_key) is not None:
            need = max(need, float(quota[min_key]) - target.counts(qtype).get(key, 0))
    return need


def _slots_owed(target, qtype, quotas):
    """Regular slots this packet still owes to categories below their minimum.
    A question nobody is short of may not take one of them, or the History
    question written next week has nowhere to go."""
    min_key = 'min_tu' if qtype == 'tu' else 'min_bs'
    owed = 0
    for key, quota in quotas.items():
        if not key or not (len(key) == 1 or key[0] == POOL):
            continue
        minimum = quota.get(min_key)
        if minimum is not None:
            owed += max(0, int(float(minimum)) - target.counts(qtype).get(key, 0))
    return owed


def _order_rules(qset):
    """{('tossup'|'bonus', id): [(kind, packets, this is the source, other key)]}
    for the set's before/after/apart rules between questions."""
    rules = {}
    for c in qset.order_constraints.all():
        src, dst = (c.source_type, c.source_id), (c.target_type, c.target_id)
        rules.setdefault(src, []).append((c.kind, c.packets, True, dst))
        rules.setdefault(dst, []).append((c.kind, c.packets, False, src))
    return rules


def _order_allows(rules, key, position, where):
    """Whether the question `key` may sit in the packet at `position`, given
    where the questions its rules name are (`where`: key -> position). A rule
    about a question that is in no packet yet cannot be broken."""
    for kind, packets, is_source, other in rules.get(key, ()):
        there = where.get(other)
        if there is None:
            continue
        a, b = (position, there) if is_source else (there, position)
        if kind == QuestionOrderConstraint.BEFORE:
            ok = a < b
        elif kind == QuestionOrderConstraint.AFTER:
            ok = a > b
        else:
            ok = abs(a - b) >= packets
        if not ok:
            return False
    return True


def _seat(open_numbers, items, tops, across, rnd):
    """Give each new question one of a packet's open numbers, keeping it off
    the category of the questions either side and, where that is free, off
    the category of the other type's question at the same number.
    `tops` ({number: top category}) is updated. -> [(number, question)]"""
    remaining = list(items)
    rnd.shuffle(remaining)
    out = []
    for number in open_numbers:
        if not remaining:
            break

        def clash(item):
            top = _top_of(item)
            return ((top == tops.get(number - 1)) + (top == tops.get(number + 1))
                    + 0.5 * (top == across.get(number)))
        pick = min(remaining, key=clash)
        remaining.remove(pick)
        tops[number] = _top_of(pick)
        out.append((number, pick[0]))
    return out


def place_unpacketized(qset, created_by, seed=None):
    """Put unpacketized questions into the open regular slots of the set's
    packets, obeying what auto_packetize obeys: the per-packet maximums at
    every level, pools, linked groups, sub-category caps and "tossup and bonus
    never from the same" rules -- counted against what each packet already
    holds -- plus the set's before/after/apart rules between questions.

    A packet's minimums come first: a question goes where its category is
    still short, and a question no packet is short of may not take a slot some
    other category is owed. What has no legal home stays unpacketized.

    Missing packets are created up to the set's packet count, never past it.
    Nothing already in a packet moves.

    -> {'placed', 'prior' (undo states), 'left', 'created' (packets)}"""
    rnd = random.Random(seed)
    out = {'placed': 0, 'prior': [], 'left': 0, 'created': 0}
    kinds = [('tu', 'tossup', Tossup, qset.tossups_per_packet or 20)]
    if not qset.tossups_only:
        kinds.append(('bs', 'bonus', Bonus, qset.bonuses_per_packet or 20))

    loose = {}
    for qtype, name, model, per in kinds:
        loose[qtype] = [(q, get_path_parts(q.category)) for q in
                        model.objects.filter(question_set=qset, packet=None)
                        .select_related('category').order_by('id')]
    if not any(loose.values()):
        return out

    def regular_packets():
        return [p for p in sorted_packets(qset) if p.packet_name != EXTRAS_PACKET_NAME]

    packets = regular_packets()
    if len(packets) < (qset.num_packets or 0):
        _ensure_packets(qset, qset.num_packets, created_by)
        out['created'] = len(regular_packets()) - len(packets)
        packets = regular_packets()
    if not packets:
        out['left'] = sum(len(v) for v in loose.values())
        return out

    quotas = build_quota_dict(qset)
    targets = [PacketTarget(p, i) for i, p in enumerate(packets)]
    pools = pool_map(quotas)
    for t in targets:
        t.pool_of = pools
        t.different = rule_settings(quotas)
        t.groups = group_settings(quotas)
        t.child_caps = child_cap_settings(quotas)
    by_packet = {t.packet.id: t for t in targets}

    # The packets as they stand. A question numbered past the regular count
    # is a tiebreaker, which the quotas do not count.
    position = {p.id: i for i, p in enumerate(sorted_packets(qset))}
    where = {}
    tops = {qtype: {t.packet.id: {} for t in targets} for qtype, _, _, _ in kinds}
    for qtype, name, model, per in kinds:
        for q in (model.objects.filter(question_set=qset).exclude(packet=None)
                  .select_related('category')):
            if q.packet_id in position:
                where[(name, q.id)] = position[q.packet_id]
            target = by_packet.get(q.packet_id)
            if target is None or (q.question_number or 0) > per:
                continue
            parts = get_path_parts(q.category)
            target.take(q, parts, qtype)
            if q.question_number:
                tops[qtype][q.packet_id][q.question_number] = parts[0] if parts else ''

    rules = _order_rules(qset)
    changed = {}
    for qtype, name, model, per in kinds:
        new = {t.packet.id: [] for t in targets}

        def legal(question, parts, target):
            return (target.can_take(parts, qtype, per, quotas)
                    and _order_allows(rules, (name, question.id), position[target.packet.id], where))

        def give(question, parts, target):
            target.take(question, parts, qtype)
            new[target.packet.id].append((question, parts))
            where[(name, question.id)] = position[target.packet.id]

        # Categories a leaf at a time, so one subcategory does not arrive in a run.
        by_top = {}
        for question, parts in loose[qtype]:
            by_top.setdefault(parts[:1], {}).setdefault(parts, []).append((question, parts))
        ordered = []
        for top in sorted(by_top, key=lambda t: -sum(len(v) for v in by_top[t].values())):
            ordered += _interleave_groups([g for _, g in sorted(by_top[top].items())], rnd)

        # First where a packet is short of the question's category...
        waiting = []
        for question, parts in ordered:
            short = [(t, _packet_need(t, parts, qtype, quotas)) for t in targets
                     if legal(question, parts, t)]
            short = [(t, need) for t, need in short if need > 0]
            if short:
                short.sort(key=lambda x: (-x[1], len(x[0].regular(qtype)), rnd.random()))
                give(question, parts, short[0][0])
            else:
                waiting.append((question, parts))
        # ...then anywhere it is allowed that owes its free slots to nobody.
        for question, parts in waiting:
            free = [t for t in targets if legal(question, parts, t)
                    and per - len(t.regular(qtype)) > _slots_owed(t, qtype, quotas)]
            if not free:
                continue
            free.sort(key=lambda t: (
                t.counts(qtype).get(parts[:1], 0) if parts else 0,
                t.combined_count(parts[:1]) if parts else 0,
                len(t.regular(qtype)),
                t.counts(qtype).get(parts, 0),
                rnd.random()))
            give(question, parts, free[0])

        moved = []
        across = tops['tu'] if qtype == 'bs' else {}
        for t in targets:
            taken = tops[qtype][t.packet.id]
            open_numbers = [n for n in range(1, per + 1) if n not in taken]
            for number, question in _seat(open_numbers, new[t.packet.id], taken,
                                          across.get(t.packet.id, {}), rnd):
                out['prior'].append({'qtype': name, 'id': question.id,
                                     'packet_id': None, 'number': None})
                question.packet = t.packet
                question.question_number = number
                moved.append(question)
        changed[model] = moved
        out['placed'] += len(moved)
        out['left'] += len(loose[qtype]) - len(moved)

    for model, moved in changed.items():
        if moved:
            model.objects.bulk_update(moved, ['packet', 'question_number'], batch_size=200)
    return out


def _split_evenly(items, rnd):
    """Two halves with each top-level category divided between them as evenly
    as it goes: four Literature are two and two, three are two and one, and
    the odd ones are shared out so the halves stay the same size."""
    groups = {}
    for item in items:
        groups.setdefault(_top_of(item), []).append(item)
    order = sorted(groups)
    rnd.shuffle(order)
    halves = ([], [])
    for top in order:
        group = groups[top]
        rnd.shuffle(group)
        k = len(group) // 2
        halves[0].extend(group[:k])
        halves[1].extend(group[k:2 * k])
        if len(group) % 2:
            if len(halves[0]) != len(halves[1]):
                side = 0 if len(halves[0]) < len(halves[1]) else 1
            else:
                side = rnd.randrange(2)
            halves[side].append(group[-1])
    return halves


def _balanced_order(items, numbers, rnd, same_number=None, next_number=None):
    """A random order for one type's questions in a packet.

    Each top-level category is spread evenly over the two halves, and over
    the quarters within them. Inside a quarter the order is the one, of those
    tried, that least often puts a category next to itself as the packet is
    read: after the question before it, or -- for bonuses, given the tossups'
    categories by number -- after the tossup with its own number
    (`same_number`, the one that matters most) or before the tossup that
    follows (`next_number`).

    `numbers` are the question numbers the order will be given, in order."""
    import itertools
    first, second = _split_evenly(items, rnd)
    quarters = [q for half in (first, second) for q in _split_evenly(half, rnd)]
    same_number = same_number or {}
    next_number = next_number or {}
    out = []
    for quarter in quarters:
        if not quarter:
            continue
        if len(quarter) <= 6:
            tries = [list(p) for p in itertools.permutations(quarter)]
            rnd.shuffle(tries)
        else:
            tries = [rnd.sample(quarter, len(quarter)) for _ in range(400)]

        def cost(order):
            total = 0
            before = _top_of(out[-1]) if out else None
            for offset, item in enumerate(order):
                top = _top_of(item)
                number = numbers[len(out) + offset]
                total += 4 * (top == same_number.get(number))
                total += 2 * (top == next_number.get(number))
                # Between two bonuses a tossup is read, so their own
                # sequence counts for less than the tossups around them.
                total += (1 if same_number else 2) * (top == before)
                before = top
            return total
        out.extend(min(tries, key=cost))
    return out


def shuffle_packet(packet, tossups_per_packet, bonuses_per_packet, seed=None):
    """Put one packet's questions in a new random order that follows the usual
    rules for a packet: each top-level category balanced across the two halves
    (and the quarters), no category following itself where that can be helped,
    and above all a bonus kept off the category of the tossup it follows.

    Only the order changes. The questions stay in this packet and keep the
    numbers the packet was already using between them, so an empty slot stays
    empty; tiebreakers (numbered past the regular count) are left where they
    are, as are questions with no number.

    -> undo states for the questions that moved."""
    rnd = random.Random(seed)
    prior = []
    tossup_tops = {}
    for qtype, model, per in (('tossup', Tossup, tossups_per_packet),
                              ('bonus', Bonus, bonuses_per_packet)):
        questions = [q for q in model.objects.filter(packet=packet).select_related('category')
                     if q.question_number and q.question_number <= per]
        numbers = sorted(q.question_number for q in questions)
        items = [(q, get_path_parts(q.category)) for q in questions]
        if qtype == 'tossup':
            ordered = _balanced_order(items, numbers, rnd)
            tossup_tops = {n: _top_of(item) for n, item in zip(numbers, ordered)}
        else:
            ordered = _balanced_order(
                items, numbers, rnd, same_number=tossup_tops,
                next_number={n - 1: top for n, top in tossup_tops.items()})
        moved = []
        for number, (question, parts) in zip(numbers, ordered):
            if question.question_number != number:
                prior.append({'qtype': qtype, 'id': question.id, 'packet_id': packet.id,
                              'number': question.question_number})
                question.question_number = number
                moved.append(question)
        if moved:
            model.objects.bulk_update(moved, ['question_number'], batch_size=200)
    return prior
