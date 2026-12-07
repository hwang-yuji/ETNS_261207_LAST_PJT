-- 증빙 파일용 비공개 Storage 버킷
-- 공개 URL이 없고 정책도 두지 않으므로, 서버(secret 키)만 올리고 내려받을 수 있습니다.
-- 앱은 /files/<id> 에서 권한(본인 또는 관리자)을 확인한 뒤 서버가 대신 내려줍니다.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('welfare-evidence', 'welfare-evidence', false, 10485760,
        array['application/pdf', 'image/jpeg', 'image/png'])
on conflict (id) do nothing;
