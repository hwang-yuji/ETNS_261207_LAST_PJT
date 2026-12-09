-- 본인 결혼 신청의 혼인 상대(등록된 배우자). 같은 배우자와의 결혼으로 중복 지원하는지 판정할 때 쓴다.
alter table application add column if not exists partner_id bigint references family_member(id);
create index if not exists idx_app_beneficiary on application(beneficiary_id);
create index if not exists idx_app_partner on application(partner_id);
