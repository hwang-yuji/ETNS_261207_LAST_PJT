-- 할 일 테이블
create table if not exists public.todos (
  id bigint generated always as identity primary key,
  text text not null check (char_length(text) between 1 and 200),
  done boolean not null default false,
  created_at timestamptz not null default now()
);

-- RLS를 켜고 정책은 두지 않습니다.
-- 브라우저(anon 키)로는 접근할 수 없고, 서버(Vercel)가 secret 키로만 읽고 씁니다.
alter table public.todos enable row level security;
