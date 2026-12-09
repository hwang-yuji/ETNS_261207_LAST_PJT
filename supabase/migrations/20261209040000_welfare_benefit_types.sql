-- 경조사 전용 → 복리후생 전체: 규정표 항목마다 복리후생 종류와 금액 방식을 둔다.
-- benefit_type: 경조사·학자금·의료비·자기계발·건강검진·주거·생활·휴양·여가·기타 (welfare/regulations.py BENEFIT_TYPES)
-- amount_mode : FIXED(정액, amount가 지급액) / ACTUAL(실비, amount가 한도 — 직원이 실제 금액을 입력)
-- 기존 항목은 모두 경조사·정액이 된다.

alter table event_policy add column if not exists benefit_type text not null default '경조사';
alter table event_policy add column if not exists amount_mode  text not null default 'FIXED';

alter table event_policy drop constraint if exists event_policy_amount_mode_check;
alter table event_policy add constraint event_policy_amount_mode_check check (amount_mode in ('FIXED', 'ACTUAL'));
