alter table public.spots add column article_url text
 constraint news_article_url_valid check (article_url is null or
 (category='official' and created_by is null and length(article_url)<=2048 and
 article_url ~ '^https://news[.]google[.]com/rss/articles/[A-Za-z0-9_-]{16,2000}[?]oc=5$'));
create function public.attach_news_articles(items jsonb) returns integer
language plpgsql security invoker set search_path='' as $$
declare n integer;
begin
 if jsonb_array_length(items)>100 then raise exception 'batch too large'; end if;
 update public.spots s set article_url=i.url from
 jsonb_to_recordset(items) as i(id bigint,title text,summary text,url text)
 where s.id=i.id and s.title=i.title and s.comment=i.summary and s.category='official'
 and s.created_by is null and s.is_hidden=false and s.article_url is null and i.url is not null;
 get diagnostics n=row_count;
 return n;
end $$;
revoke execute on function public.attach_news_articles(jsonb) from public,anon,authenticated;
grant execute on function public.attach_news_articles(jsonb) to service_role;
