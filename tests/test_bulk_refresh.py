import unittest
import pandas as pd
from bulk_refresh import report_date,price_rows,otc_margin_rows
class BulkTests(unittest.TestCase):
    def test_dates(self):
        for d in ['20261224','1151224','115/12/24','115年12月24日']:
            self.assertEqual(report_date({'date':d}),pd.Timestamp('2026-12-24'))
        self.assertIsNone(report_date({'stat':'ok'}))
    def test_price(self):
        p={'date':'20261224','tables':[{'fields':['證券代號','證券名稱','成交股數','收盤價'],'data':[['2330','台積電','2,345,000','1,250'],['5483','中美晶','100','--']]}]}
        self.assertEqual(price_rows(p,{'2330','5483'}),{'2330':{'股價':1250.,'成交張數_張':2345.}})
    def test_otc_margin(self):
        p={'fields':['代號','資買','資餘額','資限額','券餘額'],'data':[['5483','44','123','1500','12']]}
        self.assertEqual(otc_margin_rows(p,{'5483'})['5483']['融資買進_張'],44)
if __name__=='__main__':unittest.main()
