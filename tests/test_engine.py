import os
from pathlib import Path
import tempfile
import unittest
import pandas as pd
import numpy as np
import engine as e
import update as u

class EngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.old=e.DRIVE_DB_DIR,u.DB,u.DATA,u.SITE
        e.DRIVE_DB_DIR=Path(self.tmp.name)
        u.DB=e.DRIVE_DB_DIR
        u.DATA=e.DRIVE_DB_DIR/'site/data'
        u.SITE=u.DATA.parent
        self.d=pd.DatetimeIndex(['2026-12-01','2026-12-02','2026-12-03'])
    def tearDown(self):
        e.DRIVE_DB_DIR,u.DB,u.DATA,u.SITE=self.old
        self.tmp.cleanup()
    def test_publication_gate(self):
        self.assertFalse(e.twse_release_gate('TWT93U','2026-12-01','2026-12-01 22:00')['eligible'])
        self.assertTrue(e.twse_release_gate('TWT93U','2026-12-01','2026-12-02 22:00')['eligible'])
    def test_export_and_missing(self):
        d=self.d
        u.write_json(e.DRIVE_DB_DIR/'universe.json',{'groups':{'測試':['2330']},'names':{'2330':'測試'}})
        frame=pd.DataFrame({'股價':[100,110,120],'成交張數_張':[1000,2000,3000],'券賣餘額_張':[80,np.nan,82],'融資餘額_張':[50,55,60],'融券餘額_張':[1,2,3],'融資買進_張':[10,10,10],'融資限額_張':[100,100,100]},index=d)
        e.merge_base_frame('2330',frame,{c:'test' for c in frame})
        db=pd.DataFrame({'date':d,'借券餘額_張':[100,110,120],'source_query_date':d,'fetched_at':['2026-12-03']*3})
        e.save_lending_db('2330',db)
        e.agg_merge_flow('2330',pd.DataFrame({'當日借券賣出_張':[20,20,20],'當日還券_張':[5,5,5],'當日調整_張':[0,0,0]},index=d))
        pd.Series([10000,10100,10200],index=d,name='加權指數').rename_axis('date').to_csv(e.agg_taiex_db_file())
        u.export(d.min(),d.max())
        m=u.read_json(u.DATA/'manifest.json',{})
        self.assertEqual(m['stocks'][0]['days'],3)
        self.assertEqual(len(m['aggregate']),2)
        rows=u.read_json(u.DATA/'stocks/2330.json',{})['rows']
        self.assertIsNone(rows[1]['券賣餘額_張'])
        self.assertIsNone(rows[2]['券賣單日變化_張'])
        self.assertAlmostEqual(rows[0]['融資使用率_%'],50)
    def test_budget_cache(self):
        class Response:
            status_code=200
        count=[]
        def get(url,**kw): count.append(url);return Response()
        b=u.RequestBudget(2,1)
        g=b.wrap(get)
        g('https://example.com');g('https://example.com')
        self.assertEqual(len(count),1)
        g('https://example2.com')
        with self.assertRaises(u.Pause):g('https://example3.com')
if __name__=='__main__': unittest.main()
