import unittest
import numpy as np
from grid_cases import check_grid_inputs, check_card, display_bytes, WIDTH, HEIGHT


class Grid(unittest.TestCase):
    def test_face_normals_from_both_triangles_and_poles(self):
        from grid_reference import sphere_planes

        # Geometric oracle from corners and cross products, independent
        # of the spherical-coordinate inversion used on the capture.
        def vertex(i,j):
            a = np.pi*(i/48-1)
            b = np.pi*j/48
            return np.array([np.sin(b)*np.sin(a),np.cos(b),np.sin(b)*np.cos(a)])

        for j in (0,6,18,23,24,47):
            for i in (0,25,56,95):
                a,b = vertex(i,j), vertex(i+1,j)
                c,d = vertex(i,j+1), vertex(i+1,j+1)
                for p,q,r in ((a,c,b),(b,c,d)):
                    face = np.cross(q-p,r-p)
                    if np.linalg.norm(face)<1e-8:
                        continue
                    face /= np.linalg.norm(face)
                    for weights in ((.5,.25,.25),(.2,.79,.01),(.03,.09,.88)):
                        smooth = weights[0]*p+weights[1]*q+weights[2]*r
                        smooth /= np.linalg.norm(smooth)
                        np.testing.assert_allclose(sphere_planes(smooth),face,rtol=1e-12,atol=1e-12)
                        self.assertFalse(np.allclose(smooth,face,atol=1e-5))

    def test_fully_blocked_pixels_have_no_direct_light(self):
        from grid_reference import check_occlusion
        # Two resolved pixels. Only the first loses its last lit sample.
        lit = np.array([[1,0,1,1],[0,0,1,0]],bool)
        visible = np.array([[0,1,0,1],[1,0,0,1]],bool)
        image = np.array([[[0.,0.,0.],[.30,.20,.11]]])
        mask = np.ones((1,2),bool)
        self.assertEqual(check_occlusion(lit,visible,mask,image),(3,2,1))
        for channel in range(3):
            broken = image.copy()
            broken[0,0,channel] = 1.e-7
            with self.assertRaisesRegex(ValueError,"blocked"):
                check_occlusion(lit,visible,mask,broken)
            self.assertEqual(check_occlusion(lit,visible,~mask,broken),(0,0,0))

    def test_material_axes_and_floor(self):
        image = np.zeros((HEIGHT,WIDTH,4),np.float32)
        with self.assertRaises(ValueError):
            check_grid_inputs(image)
        for i in range(11):
            for j in range(11):
                x,y = 157+98*j,211+91*i
                image[y-22:y+22,x-22:x+22] = [i/10,j/10,max(.06,j/10)**2,1]
        with self.assertRaises(ValueError):
            check_grid_inputs(image)
        image[877,1318:1824,1] = np.linspace(.01,.98,506)
        check_grid_inputs(image)
        with self.assertRaises(ValueError):
            check_grid_inputs(image[:,:,[1,0,2,3]])
        image[211,157,2] = 0
        with self.assertRaises(ValueError):
            check_grid_inputs(image)

    def test_card(self):
        shape = (HEIGHT,WIDTH,3)
        linear = np.full(shape,.18,np.float32)
        display = np.full(shape,display_bytes([.18]*3),np.uint8)
        check_card(linear,display,1)
        with self.assertRaises(ValueError):
            check_card(linear*float(np.pi),display,1)
        with self.assertRaises(ValueError):
            check_card(linear,display_bytes(display/255),1)
