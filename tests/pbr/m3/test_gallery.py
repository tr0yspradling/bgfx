"""Only publish internally consistent, original review files into a new local folder."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from review_gallery import copy_checked, summarize, same_build
from experiment import sha256


class Gallery(unittest.TestCase):
    def test_review_identifies_four_captures_without_granting_approval(self):
        from review_gallery import review_form
        files={name+'.'+suffix:(str(i+1)*64)
               for i,(name,suffix) in enumerate((('studio','png'),('studio','mp4'),
                                                 ('outdoor','png'),('outdoor','mp4')))}
        study=dict(package=dict(build_id='9'*64),bake_manifest='a'*64,programs_sha256='b'*64,
                   request=dict(human_review='pending'))
        note=review_form(study,files)
        for name,digest in files.items():
            self.assertIn(name,note)
            self.assertIn(digest,note)
        self.assertIn('Pending human review',note)
        self.assertIn('9'*64,note)
        self.assertIn('a'*64,note)
        self.assertIn('b'*64,note)
        self.assertNotIn('approved',note.lower())
        study['request']['human_review']='accepted'
        self.assertRaises(ValueError,review_form,study,files)
        study['request']['human_review']='pending'
        files.pop('outdoor.mp4')
        self.assertRaises(ValueError,review_form,study,files)

    def test_replacement(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)
            src=path/'in'
            dst=path/'out'
            src.write_bytes(b'original')
            digest=sha256(src)
            src.write_bytes(b'wrong')
            self.assertRaises(ValueError,copy_checked,src,dst,digest)
            self.assertFalse(dst.exists())
            src.write_bytes(b'original')
            copy_checked(src,dst,digest)
            self.assertEqual(src.read_bytes(),dst.read_bytes())
            self.assertRaises(ValueError,copy_checked,src,dst,digest)

    def test_build(self):
        a={'package':{'build_id':'a'*64},'result':'pass'}
        same_build(a,[a,a])
        for target in (dict(a,package={'build_id':'b'*64}),dict(a,result='fail')):
            self.assertRaises(ValueError,same_build,a,[a,target])

    def test_worst(self):
        rows=[dict(sky='studio',object='paint',channel=c,group=g,nrms=x,passed='True',limit=.05)
              for c in 'RGB' for g,x in (('full',.001),('bright',.002),('other',.003))]
        self.assertEqual(summarize(rows,'studio','paint'),.003)
        for bad in (rows[:8],rows[:8]+rows[:1],rows[:8]+[dict(rows[8],nrms=.051)],
                    rows[:8]+[dict(rows[8],passed='False')]):
            self.assertRaises(ValueError,summarize,bad,'studio','paint')


if __name__=='__main__':
    unittest.main()
