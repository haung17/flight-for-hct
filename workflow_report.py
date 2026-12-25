"""Readable Actions outcome, never confusing restored state with this run."""
import os
from pathlib import Path
import re
import sys

from destination_search import describe_checks
from discord_notify import deliver
from runtime import ServiceError, load_json
import manual_review


def report(info, env):
    lines = ['## 機票監控執行結果', '', f"查價步驟：{env.get('SCAN_OUTCOME', 'unknown')}"]
    current = (bool(env.get('GITHUB_RUN_ID')) and info.get('run_id') == env.get('GITHUB_RUN_ID')
               and info.get('run_attempt') == env.get('GITHUB_RUN_ATTEMPT'))
    if not current:
        lines += ['', '本輪未產生新的查價結果紀錄；還原的歷史紀錄不代表本輪已查價或已推播。',
                  '若為 preview／test-discord，請查看 Search and notify；若步驟失敗或跳過，請查看上方錯誤。']
        return '\n'.join(lines) + '\n'
    audit, fetch = info.get('verification', {}), info.get('fetch', {})
    failed, skipped = fetch.get('failed_queries', 0), fetch.get('skipped_queries', 0)
    labels = {'sent':'已送達摘要', 'no-new-alerts':'候選掃描完成，沒有新降價通知',
              'already-delivered':'原時段已送達，本次沒有重複查詢', 'outside-schedule':'未查詢：不在本機執行時段',
              'partial':'來源不完整，請查看錯誤', 'delivery-failed':'Discord 發送失敗', 'pending':'本輪尚未完成'}
    checks = ['本輪查核：' + describe_checks(audit['records'])] if audit.get('records') else []
    lines += ['', f"結果：{labels.get(info.get('status'), '未完成／未知狀態')}",
              f"實際執行：{info.get('at', '未記錄')}",
              f"原排程：{info.get('scheduled_for') or '手動／本機'}",
              f"快取查詢：{fetch.get('requests', 0)} 次請求；{failed+skipped} 筆沒有結果（失敗 {failed}、時間不足 {skipped}）",
              f"候選票價：{audit.get('cache_candidates', audit.get('candidate_count', 0))} 筆",
              f"即時查核：{audit.get('attempted', 0)} 組；SerpAPI：{audit.get('queries', 0)} 次",
              *checks,
              f"合格票價：{info.get('fares', 0)} 筆；已送票價卡片：{info.get('sent', 0)} 筆",
              f"手動比價：{info.get('review_cities', 0)} 城市／{info.get('review_options', 0)} 組日期；參考城市卡片已送 {info.get('review_sent', 0)}／{info.get('review_selected', 0)} 張（托運未確認）",
              f"Discord 送達確認：{'有' if info.get('discord_acknowledged') else '本輪無'}",
              f"互動表格附件：{'已確認送達' if info.get('dashboard_sent') else '本輪未送達'}；歷史路線 {info.get('history_routes',0)} 條；觀測新低 {info.get('history_new_lows',0)} 條",
              f"資料來源問題：{len(info.get('errors', []))} 項"]
    if audit.get('skip_reason'):
        lines += ['', '未查核原因：' + audit['skip_reason']]
    return '\n\n'.join(lines) + '\n'


def notify_failure(env):
    repo, run_id = env.get('GITHUB_REPOSITORY', ''), env.get('GITHUB_RUN_ID', '')
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo) or not run_id.isdigit():
        raise ServiceError('工作流程連結無法驗證')
    deliver('⚠ 機票監控工作流程失敗', [],
            '這輪查價、推播或狀態保存未完整完成，不能判定沒有便宜票。\n'
            f'執行紀錄：https://github.com/{repo}/actions/runs/{run_id}')
    print('Discord 已確認收到工作流程失敗通知')


def main():
    if '--notify-failure' in sys.argv:
        notify_failure(os.environ)
        return
    try:
        info = load_json(Path(__file__).resolve().parent / 'data/last_run.json', {})
    except ServiceError:
        info = {}
    content = report(info, os.environ)
    try:
        review = load_json(Path(__file__).resolve().parent / 'data/manual_review.json', {})
        if (os.environ.get('GITHUB_RUN_ID') and review.get('run_id') == os.environ['GITHUB_RUN_ID']
                and review.get('run_attempt') == os.environ.get('GITHUB_RUN_ATTEMPT')):
            content += '\n' + manual_review.markdown(review)
    except ServiceError:
        content += '\n本輪手動比價清單讀取失敗。\n'
    print(content)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as handle:
            handle.write(content)


if __name__ == '__main__':
    main()
